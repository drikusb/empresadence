import mimetypes
from pathlib import Path

from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.views.generic import (
    TemplateView, CreateView, UpdateView, ListView, DetailView, FormView, View,
)
from django.db import connection, models, transaction
from django.db.utils import OperationalError
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, get_object_or_404, render
from django.db.models import Prefetch, Q
from django.utils.cache import patch_cache_control
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.urls import reverse_lazy, reverse
from django.views.decorators.cache import never_cache
from django.contrib import messages
from django.contrib.auth.models import User

from .models import Membership, Organization, OrganizationInvitation, Team, UserProfile
from .forms import (
    InviteUserForm, OrganizationForm, OrganizationSettingsForm, TeamForm, TeamMemberForm,
    TerminologyForm, UserProfileForm,
)
from .scoping import (
    SESSION_TEAM_KEY, OrgScopedMixin, get_active_org, get_active_team, get_org_object_or_404,
    get_user_orgs, is_org_admin, is_team_leader, set_active_org,
)
from .team_scope import SCOPE_ALL, get_scope, get_visible_teams
from .terminology import get_terms


class AdminRequiredMixin(UserPassesTestMixin):
    """Allow only admins of the active organisation (and superusers)."""

    def test_func(self):
        user = self.request.user
        if not user.is_authenticated:
            return False
        return is_org_admin(user, get_active_org(self.request))


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@method_decorator(never_cache, name='dispatch')
class HealthzView(View):
    """Unauthenticated liveness/readiness probe for load balancers and container healthchecks."""

    def get(self, request, *args, **kwargs):
        try:
            connection.ensure_connection()
        except OperationalError:
            return JsonResponse({'status': 'db-unavailable'}, status=503)
        return JsonResponse({'status': 'ok'})


# ---------------------------------------------------------------------------
# Home / first-run
# ---------------------------------------------------------------------------

class HomeView(LoginRequiredMixin, TemplateView):
    """The dashboard: counts across every team the user may see, or the active team alone.

    The scope is switched with ``?scope=all|team`` and kept under its own session
    key, apart from the Rocks and Scorecards lists. Unlike those lists it starts
    wide, so the first thing a user sees is the whole of what they may see.
    """

    template_name = 'home.html'
    scope_session_key = 'dashboard_scope'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            if not Organization.objects.exists() and request.user.is_superuser:
                return redirect('accounts:org_setup')
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from apps.rocks.models import Rock
        from apps.issues.models import Issue
        from apps.todos.models import ToDo
        from apps.meetings.models import Meeting
        from apps.meetings.segments import resolve_agenda
        from apps.scorecards.models import ScorecardEntry, _current_week_start
        from apps.vision.structure import structure_for

        ctx = super().get_context_data(**kwargs)
        org = get_active_org(self.request)
        ctx['org'] = org
        ctx['vision_group_labels'] = [
            group.label for page in structure_for(org) for group in page.groups
        ]
        scope = get_scope(self.request, self.scope_session_key, default=SCOPE_ALL)
        active_team = get_active_team(self.request)
        visible_teams = list(get_visible_teams(self.request))
        if scope == SCOPE_ALL:
            teams = visible_teams
        else:
            teams = [active_team] if active_team else []
        ctx.update({
            'scope': scope,
            'active_team': active_team,
            'visible_teams': visible_teams,
            'scoped_teams': teams,
        })

        if teams:
            visible_rocks = Rock.objects.visible_to(self.request.user)
            ctx['active_rocks'] = visible_rocks.filter(team__in=teams).exclude(
                status__in=[Rock.STATUS_COMPLETE, Rock.STATUS_DROPPED]
            ).count()
            ctx['off_track_rocks'] = visible_rocks.filter(
                team__in=teams, status=Rock.STATUS_OFF_TRACK
            ).count()

            ctx['open_issues'] = Issue.objects.filter(
                originating_team__in=teams
            ).exclude(
                status__in=[Issue.STATUS_RESOLVED, Issue.STATUS_DROPPED]
            ).count()

            ctx['open_todos'] = ToDo.objects.filter(
                status=ToDo.STATUS_OPEN
            ).filter(
                models.Q(team__in=teams) | models.Q(owner=self.request.user)
            ).count()

            next_meeting = Meeting.objects.filter(
                team__in=teams,
                status__in=[Meeting.STATUS_SCHEDULED, Meeting.STATUS_ACTIVE],
            ).order_by('scheduled_date').first()
            ctx['next_meeting'] = next_meeting
            if next_meeting:
                resolved = resolve_agenda(next_meeting.agenda, get_terms(self.request))
                ctx['next_meeting_segment'] = resolved[next_meeting.current_segment]['name']

            week_start = _current_week_start()
            total_entries = ScorecardEntry.objects.filter(
                metric__scorecard__team__in=teams, period_start=week_start
            ).count()
            off_track_entries = ScorecardEntry.objects.filter(
                metric__scorecard__team__in=teams, period_start=week_start, on_track=False
            ).count()
            ctx['scorecard_total'] = total_entries
            ctx['scorecard_off_track'] = off_track_entries

        return ctx


# ---------------------------------------------------------------------------
# Organization
# ---------------------------------------------------------------------------

class OrgSetupView(LoginRequiredMixin, CreateView):
    """Create an organisation. Anyone may create the first; only superusers may add more."""

    model = Organization
    form_class = OrganizationForm
    template_name = 'accounts/org_setup.html'
    success_url = reverse_lazy('home')

    def dispatch(self, request, *args, **kwargs):
        host_org = getattr(request, 'host_org', None)
        if host_org is not None:
            messages.info(
                request,
                f'This address belongs to {host_org.name}. '
                f'To create another organisation, use the main site address.',
            )
            return redirect('home')
        if request.user.is_authenticated and not self._may_create(request.user):
            return redirect('home')
        return super().dispatch(request, *args, **kwargs)

    @staticmethod
    def _may_create(user):
        return user.is_superuser or not Organization.objects.exists()

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['is_first_org'] = not Organization.objects.exists()
        return ctx

    def form_valid(self, form):
        org = form.save()
        Membership.objects.create(
            user=self.request.user, organization=org, role=Membership.ROLE_ADMIN
        )
        set_active_org(self.request, org)
        messages.success(self.request, f'Organisation "{org.name}" is set up. Now create your first team.')
        return redirect(reverse('accounts:team_create'))


class OrgSwitchView(LoginRequiredMixin, View):
    """POST-only: make one of the user's organisations the active one."""

    def post(self, request, pk):
        orgs = get_user_orgs(request.user)
        host_org = getattr(request, 'host_org', None)
        if host_org is not None:
            orgs = orgs.filter(pk=host_org.pk)
        org = get_object_or_404(orgs, pk=pk)
        set_active_org(request, org)
        return redirect('home')


class OrgDetailView(LoginRequiredMixin, TemplateView):
    template_name = 'accounts/org_detail.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        org = get_active_org(self.request)
        ctx['org'] = org
        if org:
            ctx['teams'] = Team.objects.filter(organization=org).prefetch_related('members')
            ctx['memberships'] = (
                Membership.objects
                .filter(organization=org)
                .select_related('user', 'user__profile')
                .order_by('user__first_name', 'user__username')
            )
        return ctx


class OrgSettingsView(LoginRequiredMixin, AdminRequiredMixin, UpdateView):
    """Edit the active organisation's name and branding."""

    model = Organization
    form_class = OrganizationSettingsForm
    template_name = 'accounts/org_settings.html'
    success_url = reverse_lazy('accounts:org_detail')

    def get_object(self, queryset=None):
        org = get_active_org(self.request)
        # A separate instance, so a rejected submission does not leak its
        # values into the brand the navbar and <head> are rendered from.
        return get_object_or_404(Organization, pk=org.pk if org else None)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        form = ctx['form']
        ctx['org'] = self.object
        ctx['field_groups'] = [
            ('Identity', 'bi-building', [form[f] for f in ('name', 'display_name', 'tagline', 'logo', 'favicon')]),
            ('Appearance', 'bi-palette', [form['primary_color'], form['navbar_style']]),
            ('Email', 'bi-envelope', [form['support_email'], form['email_from_name']]),
        ]
        return ctx

    def form_valid(self, form):
        messages.success(self.request, 'Branding updated.')
        return super().form_valid(form)


class OrgTerminologyView(LoginRequiredMixin, AdminRequiredMixin, FormView):
    """Rename the building blocks for the active organisation."""

    form_class = TerminologyForm
    template_name = 'accounts/org_terminology.html'
    success_url = reverse_lazy('accounts:org_terminology')

    def get_org(self):
        org = get_active_org(self.request)
        return get_object_or_404(Organization, pk=org.pk if org else None)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['terms'] = get_terms(self.request)
        return kwargs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['org'] = self.get_org()
        return ctx

    def post(self, request, *args, **kwargs):
        if request.POST.get('reset'):
            org = self.get_org()
            org.terminology = {}
            org.save(update_fields=['terminology', 'updated_at'])
            messages.success(request, 'Terminology reset to defaults.')
            return redirect(self.get_success_url())
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        form.save(self.get_org())
        messages.success(self.request, 'Terminology updated.')
        return super().form_valid(form)


# ---------------------------------------------------------------------------
# Teams
# ---------------------------------------------------------------------------

class TeamListView(LoginRequiredMixin, ListView):
    model = Team
    template_name = 'accounts/team_list.html'
    context_object_name = 'teams'

    def get_queryset(self):
        org = get_active_org(self.request)
        if not org:
            return Team.objects.none()
        return Team.objects.filter(organization=org).prefetch_related('members')


class TeamCreateView(LoginRequiredMixin, AdminRequiredMixin, CreateView):
    model = Team
    form_class = TeamForm
    template_name = 'accounts/team_form.html'
    success_url = reverse_lazy('accounts:team_list')

    def form_valid(self, form):
        org = get_active_org(self.request)
        if not org:
            messages.error(
                self.request,
                'The team was not created because your account is not in an organisation yet. '
                'Ask an admin of your organisation to invite you, then add the team again.',
            )
            return redirect('home')
        form.instance.organization = org
        messages.success(self.request, f'Team "{form.instance.name}" created.')
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['action'] = 'Create'
        return ctx


class TeamUpdateView(LoginRequiredMixin, AdminRequiredMixin, OrgScopedMixin, UpdateView):
    model = Team
    org_lookup = 'organization'
    form_class = TeamForm
    template_name = 'accounts/team_form.html'

    def get_success_url(self):
        messages.success(self.request, 'Team updated.')
        return reverse('accounts:team_detail', kwargs={'pk': self.object.pk})

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['action'] = 'Edit'
        return ctx


class TeamDetailView(LoginRequiredMixin, OrgScopedMixin, DetailView):
    model = Team
    org_lookup = 'organization'
    template_name = 'accounts/team_detail.html'
    context_object_name = 'team'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        org = self.object.organization
        members = self.object.members.select_related('user').order_by('user__first_name', 'user__username')
        roles = dict(
            Membership.objects.filter(organization=org).values_list('user_id', 'role')
        )
        role_labels = dict(Membership.ROLE_CHOICES)
        for profile in members:
            profile.role_display = role_labels.get(roles.get(profile.user_id), '')
        ctx['members'] = members
        ctx['member_form'] = TeamMemberForm(
            organization=org,
            initial={'users': [p.user for p in members]},
        )
        ctx['is_admin'] = is_org_admin(self.request.user, org)
        ctx['can_manage_members'] = ctx['is_admin'] or is_team_leader(self.request.user, self.object)
        return ctx


class TeamMembersUpdateView(LoginRequiredMixin, UserPassesTestMixin, FormView):
    """An org Admin, or the Leader of this specific team, may change its members."""

    form_class = TeamMemberForm
    http_method_names = ['post']

    def test_func(self):
        return is_org_admin(self.request.user, self.get_team().organization) or is_team_leader(
            self.request.user, self.get_team()
        )

    def get_team(self):
        return get_org_object_or_404(
            self.request, Team, org_lookup='organization', pk=self.kwargs['pk']
        )

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['organization'] = self.get_team().organization
        return kwargs

    def form_valid(self, form):
        from apps.audit.services import record

        team = self.get_team()
        selected_users = set(form.cleaned_data['users'])
        org_profiles = UserProfile.objects.filter(
            user__memberships__organization=team.organization
        )
        current_member_ids = set(
            UserProfile.objects.filter(teams=team).values_list('user_id', flat=True)
        )
        acting_as_admin = is_org_admin(self.request.user, team.organization)
        admin_user_ids = set(
            Membership.objects.filter(
                organization=team.organization, role=Membership.ROLE_ADMIN
            ).values_list('user_id', flat=True)
        )

        added, removed, blocked = [], [], []
        for profile in org_profiles:
            was_member = profile.user_id in current_member_ids
            wants_member = profile.user in selected_users
            if (
                was_member and not wants_member and not acting_as_admin
                and profile.user_id in admin_user_ids
            ):
                # A Team Leader may remove another Leader or a Member, but only
                # an Admin may remove an Admin from a team.
                blocked.append(profile.user.get_full_name() or profile.user.get_username())
                continue
            if wants_member:
                if not was_member:
                    added.append(profile.user.get_username())
                profile.teams.add(team)
            else:
                if was_member:
                    removed.append(profile.user.get_username())
                profile.teams.remove(team)

        if added or removed:
            record(
                'team.members_changed', request=self.request, organization=team.organization,
                target=team, details={'added': added, 'removed': removed},
            )
        if blocked:
            messages.warning(
                self.request,
                f'{", ".join(blocked)} is an Admin and stays on the team — only an Admin '
                'can remove an Admin.' if len(blocked) == 1 else
                f'{", ".join(blocked)} are Admins and stay on the team — only an Admin '
                'can remove an Admin.',
            )
        messages.success(self.request, 'Team members updated.')
        return redirect('accounts:team_detail', pk=team.pk)

    def form_invalid(self, form):
        return redirect('accounts:team_detail', pk=self.kwargs['pk'])


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------

class ProfileView(LoginRequiredMixin, TemplateView):
    template_name = 'accounts/profile.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        profile, _ = UserProfile.objects.get_or_create(user=self.request.user)
        ctx['profile'] = profile
        ctx['memberships'] = self.request.user.memberships.select_related('organization')
        ctx['invitations'] = (
            self.request.user.organization_invitations
            .filter(OrganizationInvitation.open_q(), expires_at__gt=timezone.now())
            .select_related('organization')
        )
        ctx['teams'] = profile.teams.select_related('organization')
        return ctx


class ProfileEditView(LoginRequiredMixin, UpdateView):
    model = UserProfile
    form_class = UserProfileForm
    template_name = 'accounts/profile_edit.html'
    success_url = reverse_lazy('accounts:profile')

    def get_object(self, queryset=None):
        profile, _ = UserProfile.objects.get_or_create(user=self.request.user)
        return profile

    def form_valid(self, form):
        messages.success(self.request, 'Profile updated.')
        return super().form_valid(form)


class MediaAvatarView(LoginRequiredMixin, View):
    """Serve an avatar only to its owner, a superuser, or members of a shared organisation.

    Avatars are personal data, so they must not be fetched by anyone who guesses
    the URL. Unknown files and files the requester may not see both give 404, so
    the response never confirms that a particular avatar exists.
    """

    def get(self, request, name):
        avatar_root = Path(settings.MEDIA_ROOT, 'avatars').resolve()
        path = avatar_root.joinpath(name).resolve()
        if avatar_root not in path.parents:
            raise Http404
        profile = (
            UserProfile.objects.select_related('user')
            .filter(avatar=f'avatars/{name}')
            .first()
        )
        if profile is None or not self.can_view(request.user, profile.user):
            raise Http404
        if not path.is_file():
            raise Http404

        content_type = mimetypes.guess_type(name)[0] or 'application/octet-stream'
        if settings.MEDIA_ACCEL_REDIRECT:
            response = HttpResponse(content_type=content_type)
            response['X-Accel-Redirect'] = f'/_protected_media/avatars/{name}'
        else:
            response = FileResponse(open(path, 'rb'), content_type=content_type)
        patch_cache_control(response, private=True)
        return response

    @staticmethod
    def can_view(viewer, owner):
        if viewer == owner or viewer.is_superuser:
            return True
        return get_user_orgs(viewer).filter(memberships__user=owner).exists()


# ---------------------------------------------------------------------------
# Users (admin only)
# ---------------------------------------------------------------------------

class UserListView(LoginRequiredMixin, AdminRequiredMixin, ListView):
    model = Membership
    template_name = 'accounts/user_list.html'
    context_object_name = 'memberships'

    def get_queryset(self):
        org = get_active_org(self.request)
        if not org:
            return Membership.objects.none()
        org_teams = Team.objects.filter(organization=org)
        return (
            Membership.objects
            .filter(organization=org)
            .select_related('user', 'user__profile')
            .prefetch_related(Prefetch('user__profile__teams', queryset=org_teams))
            .order_by('user__first_name', 'user__username')
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        org = get_active_org(self.request)
        ctx['org'] = org
        ctx['role_choices'] = Membership.ROLE_CHOICES
        ctx['invitations'] = (
            OrganizationInvitation.objects
            .filter(OrganizationInvitation.open_q(), organization=org)
            .select_related('user', 'invited_by')
            .prefetch_related('teams')
            if org else []
        )
        return ctx


class MembershipRoleUpdateView(LoginRequiredMixin, AdminRequiredMixin, View):
    """Change a member's role. An organisation may never be left with no Admin."""

    def post(self, request, pk):
        from apps.audit.services import record

        new_role = request.POST.get('role')
        if new_role not in dict(Membership.ROLE_CHOICES):
            messages.error(
                request, 'That is not a valid role. Choose Admin, Team Leader or Team Member.'
            )
            return redirect('accounts:user_list')

        with transaction.atomic():
            membership = get_org_object_or_404(
                request, Membership.objects.select_for_update(),
                org_lookup='organization', pk=pk,
            )
            old_role = membership.role
            name = membership.user.get_full_name() or membership.user.username

            if old_role == new_role:
                return redirect('accounts:user_list')

            if old_role == Membership.ROLE_ADMIN:
                # Locked together with the row above, so two concurrent demotions
                # can't both see an "other Admin" and leave the organisation with none.
                other_active_admins = Membership.objects.select_for_update().filter(
                    organization=membership.organization, role=Membership.ROLE_ADMIN,
                    user__is_active=True,
                ).exclude(pk=membership.pk)
                if not other_active_admins.exists():
                    messages.error(
                        request,
                        f'{name} is the only Admin left, so their role cannot be changed. '
                        'Make someone else Admin first.',
                    )
                    return redirect('accounts:user_list')

            membership.role = new_role
            membership.save(update_fields=['role', 'updated_at'])
            record(
                'membership.role_changed', request=request, organization=membership.organization,
                target=membership, details={'old_role': old_role, 'new_role': new_role},
            )

        messages.success(request, f'{name} is now {membership.get_role_display()}.')
        if membership.user == request.user and old_role == Membership.ROLE_ADMIN:
            # They just gave up Admin, so the Users page (Admin-only) would 403 them.
            return redirect('home')
        return redirect('accounts:user_list')


class UserInviteView(LoginRequiredMixin, AdminRequiredMixin, FormView):
    form_class = InviteUserForm
    template_name = 'accounts/user_invite.html'
    success_url = reverse_lazy('accounts:user_list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['organization'] = get_active_org(self.request)
        return kwargs

    def form_valid(self, form):
        org = get_active_org(self.request)
        if not org:
            messages.error(
                self.request,
                'The invitation was not sent because your account is not working in an '
                'organisation at the moment. Switch to the organisation you want to invite this person to, '
                'then send it again.',
            )
            return redirect('home')

        if form.existing_user is not None:
            return self._invite_existing(form, org)

        user = User.objects.create_user(
            username=form.cleaned_data['username'],
            email=form.cleaned_data['email'],
            first_name=form.cleaned_data['first_name'],
            last_name=form.cleaned_data['last_name'],
            password=get_random_string(20),
        )
        Membership.objects.create(user=user, organization=org, role=form.cleaned_data['role'])
        for team in form.cleaned_data['teams']:
            user.profile.teams.add(team)

        self._send_invite_email(user, org)

        messages.success(
            self.request,
            f'User "{user.username}" added. They can set their password via the '
            f'"Forgot password?" link on the login page — make sure their email is correct.',
        )
        return super().form_valid(form)

    def _invite_existing(self, form, org):
        """Invite someone who already has an account; they join only if they accept."""
        with transaction.atomic():
            invitation = (
                OrganizationInvitation.objects
                .filter(OrganizationInvitation.open_q(), organization=org, user=form.existing_user)
                .first()
            ) or OrganizationInvitation(organization=org, user=form.existing_user)
            invitation.role = form.cleaned_data['role']
            invitation.invited_by = self.request.user
            invitation.expires_at = OrganizationInvitation.new_expiry()
            invitation.save()
            invitation.teams.set(form.cleaned_data['teams'])
        send_invitation(self.request, invitation)
        messages.success(
            self.request,
            f'Invitation sent to {form.cleaned_data["email"]}. '
            f'They will appear in this list once they accept.',
        )
        return redirect(self.get_success_url())

    def _send_invite_email(self, user, org):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        from apps.notifications.emails import send_user_invite_email

        base = org.site_url or self.request.build_absolute_uri('/').rstrip('/')
        reset_url = base + reverse('password_reset_confirm', kwargs={
            'uidb64': urlsafe_base64_encode(force_bytes(user.pk)),
            'token': default_token_generator.make_token(user),
        })
        send_user_invite_email(user, org, reset_url)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['org'] = get_active_org(self.request)
        return ctx


def send_invitation(request, invitation):
    """Email the invitation link and note it in the audit log."""
    from apps.audit.services import record
    from apps.notifications.emails import send_organization_invitation_email

    org = invitation.organization
    base = org.site_url or request.build_absolute_uri('/').rstrip('/')
    send_organization_invitation_email(invitation, base + invitation.get_absolute_url())
    record(
        'invitation.sent', request=request, organization=org, target=invitation,
        details={'role': invitation.role},
    )


class InvitationAdminView(LoginRequiredMixin, AdminRequiredMixin, View):
    """POST-only base: an open invitation of the active organisation, or 404."""

    def post(self, request, pk):
        invitation = get_object_or_404(
            OrganizationInvitation.objects.filter(OrganizationInvitation.open_q()),
            pk=pk, organization=get_active_org(request),
        )
        self.handle(request, invitation)
        return redirect('accounts:user_list')


class InvitationResendView(InvitationAdminView):
    def handle(self, request, invitation):
        invitation.expires_at = OrganizationInvitation.new_expiry()
        invitation.invited_by = request.user
        invitation.save(update_fields=['expires_at', 'invited_by'])
        send_invitation(request, invitation)
        messages.success(request, f'Invitation sent again to {invitation.user.email}.')


class InvitationWithdrawView(InvitationAdminView):
    def handle(self, request, invitation):
        from apps.audit.services import record

        invitation.withdrawn_at = timezone.now()
        invitation.save(update_fields=['withdrawn_at'])
        record(
            'invitation.withdrawn', request=request,
            organization=invitation.organization, target=invitation,
        )
        messages.success(request, f'Invitation to {invitation.user.email} withdrawn.')


@method_decorator(never_cache, name='dispatch')
class InvitationRespondView(LoginRequiredMixin, View):
    """The invited person accepts or declines.

    Only the invited account can open the page, and only with the token from
    the email; anything else is a 404, so the link confirms nothing to anyone
    else. Nothing about the organisation beyond its name is shown.
    """

    template_name = 'accounts/invitation_respond.html'

    def get_invitation(self, request, pk, token):
        invitation = get_object_or_404(
            OrganizationInvitation.objects.select_related('organization', 'invited_by'),
            pk=pk, user=request.user,
        )
        if not invitation.check_token(token):
            raise Http404
        return invitation

    def get(self, request, pk, token):
        invitation = self.get_invitation(request, pk, token)
        return render(request, self.template_name, {'invitation': invitation})

    def post(self, request, pk, token):
        from apps.audit.services import record

        invitation = self.get_invitation(request, pk, token)
        if not invitation.can_be_answered:
            return render(request, self.template_name, {'invitation': invitation})

        org = invitation.organization
        if request.POST.get('action') == 'accept':
            with transaction.atomic():
                invitation.accept()
            record('invitation.accepted', request=request, organization=org, target=invitation)
            host_org = getattr(request, 'host_org', None)
            if host_org is None or host_org == org:
                set_active_org(request, org)
            messages.success(request, f'You have joined {org.name}.')
            return redirect('home')

        invitation.declined_at = timezone.now()
        invitation.save(update_fields=['declined_at'])
        record('invitation.declined', request=request, organization=org, target=invitation)
        return redirect(invitation.get_absolute_url())


# ---------------------------------------------------------------------------
# Team Switcher
# ---------------------------------------------------------------------------

def safe_next_url(request, fallback='/'):
    """Return the POSTed ``next`` URL only if it stays on this host."""
    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER') or ''
    if url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return next_url
    return fallback


class TeamSwitchView(LoginRequiredMixin, View):
    """POST-only: switch the active team stored in the session."""

    def post(self, request, pk):
        org = get_active_org(request)
        team = get_object_or_404(request.user.profile.teams, pk=pk, organization=org)
        request.session[SESSION_TEAM_KEY] = team.pk
        return redirect(safe_next_url(request))


# ---------------------------------------------------------------------------
# Global search
# ---------------------------------------------------------------------------

class SearchView(LoginRequiredMixin, View):
    template_name = 'search/results.html'

    def get(self, request):
        query = request.GET.get('q', '').strip()

        if len(query) < 2:
            return render(request, self.template_name, {'query': query, 'too_short': len(query) > 0})

        org = get_active_org(request)
        user_teams = list(request.user.profile.teams.filter(organization=org)) if org else []

        if not user_teams:
            return render(request, self.template_name, {'query': query, 'no_teams': True})

        from apps.rocks.models import Rock
        from apps.issues.models import Issue
        from apps.todos.models import ToDo

        rocks = (
            Rock.objects.visible_to(request.user)
            .filter(team__in=user_teams)
            .filter(Q(title__icontains=query) | Q(description__icontains=query))
            .select_related('owner', 'team')
            .order_by('status', 'title')[:10]
        )

        issues = (
            Issue.objects
            .filter(
                Q(originating_team__in=user_teams) | Q(delegated_to_team__in=user_teams)
            )
            .filter(Q(title__icontains=query) | Q(description__icontains=query))
            .select_related('originating_team')
            .order_by('status', '-created_at')[:10]
        )

        todos = (
            ToDo.objects
            .filter(team__in=user_teams)
            .filter(Q(title__icontains=query) | Q(description__icontains=query))
            .select_related('owner', 'team')
            .order_by('status', 'due_date')[:10]
        )

        return render(request, self.template_name, {
            'query': query,
            'rocks': rocks,
            'issues': issues,
            'todos': todos,
            'total': rocks.count() + issues.count() + todos.count(),
        })
