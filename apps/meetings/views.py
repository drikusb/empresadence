from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import View, ListView
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from .models import Meeting, MeetingNote, SegueEntry, Headline, MeetingRating
from .segments import resolve_agenda
from .forms import MeetingCreateForm, SegueEntryForm, HeadlineForm, MeetingRatingForm, CascadingMessagesForm
from apps.accounts.scoping import get_active_org, get_active_team
from apps.accounts.team_scope import (
    SCOPE_ALL, count_other_teams, get_scope, get_visible_teams, summarise_other_teams,
)
from apps.accounts.terminology import get_terms

SCOPE_SESSION_KEY = 'meetings_scope'


def get_meetings_scope(request):
    """Return the list scope: ``'team'`` (the navbar's active team) or ``'all'``.

    Shares the helpers in ``apps.accounts.team_scope`` with the Priorities and
    Metrics Board lists, so a meeting scheduled for another team no longer
    goes unseen until the user switches team (#131).
    """
    return get_scope(request, SCOPE_SESSION_KEY)


def _get_org(request):
    return get_active_org(request)


def _team_member_user_ids(team):
    return list(team.members.values_list('user_id', flat=True))


def _build_runner_context(meeting, user, terms):
    """Build full context dict for the meeting runner view.

    ``terms`` is the organisation's vocabulary; segment names are shown in it.
    """
    team = meeting.team
    resolved_segments = resolve_agenda(meeting.agenda, terms)
    segment_names = [s['name'] for s in resolved_segments]
    segment_durations = [s['duration_minutes'] for s in resolved_segments]
    segment_templates = [s['template'] for s in resolved_segments]

    # Scorecards
    from apps.scorecards.models import Scorecard, ScorecardEntry, _current_week_start
    scorecards = list(
        Scorecard.objects
        .filter(team=team, is_active=True)
        .prefetch_related('metrics')
    )
    week_start = _current_week_start()
    week_entries = {
        e.metric_id: e
        for e in ScorecardEntry.objects.filter(
            metric__scorecard__team=team,
            period_start=week_start,
        ).select_related('metric')
    }

    # Rocks
    from apps.rocks.models import Rock
    q, y = Rock.current_quarter(), Rock.current_year()
    rocks = list(
        Rock.objects.visible_to(user)
        .filter(team=team, quarter=q, year=y,
                status__in=[Rock.STATUS_ON_TRACK, Rock.STATUS_OFF_TRACK])
        .select_related('owner')
        .order_by('status', 'title')
    )

    # Issues (open, for this team)
    from apps.issues.models import Issue
    issues = list(
        Issue.objects
        .filter(
            Q(originating_team=team) | Q(delegated_to_team=team),
            status__in=[Issue.STATUS_OPEN, Issue.STATUS_IN_IDS],
        )
        .select_related('originating_team')
        .order_by('issue_type', 'created_at')
    )

    # Open To-Dos for team members
    from apps.todos.models import ToDo
    member_ids = _team_member_user_ids(team)
    todos = list(
        ToDo.objects
        .filter(owner_id__in=member_ids, status=ToDo.STATUS_OPEN)
        .select_related('owner')
        .order_by('due_date', 'created_at')
    )

    # Segue entries
    segue_entries = list(meeting.segue_entries.select_related('participant').all())
    my_segue = next((e for e in segue_entries if e.participant_id == user.pk), None)

    # Headlines
    headlines = list(meeting.headlines.select_related('author', 'escalated_issue').all())

    # Ratings
    ratings = list(meeting.ratings.select_related('participant').all())
    my_rating = next((r for r in ratings if r.participant_id == user.pk), None)
    avg_rating = None
    if ratings:
        avg_rating = round(sum(r.score for r in ratings) / len(ratings), 1)

    # To-Dos created during this meeting
    new_todos = []
    if meeting.started_at:
        new_todos = list(
            ToDo.objects
            .filter(owner_id__in=member_ids, created_at__gte=meeting.started_at)
            .select_related('owner')
            .order_by('created_at')
        )

    # Notes
    all_notes = {n.segment: n for n in meeting.notes.select_related('updated_by').all()}
    current_note = all_notes.get(meeting.current_segment)
    segment_notes = [
        all_notes[i] for i in range(len(meeting.agenda)) if i in all_notes
    ]
    for note in segment_notes:
        note.segment_label = segment_names[note.segment]

    return {
        'meeting': meeting,
        'team': team,
        'segment_idx': meeting.current_segment,
        'segment_name': segment_names[meeting.current_segment],
        'segment_names': segment_names,
        'segment_duration': segment_durations[meeting.current_segment],
        'segment_template': f"meetings/segments/{segment_templates[meeting.current_segment]}",
        'is_last_segment': meeting.is_last_segment,
        'segments': list(enumerate(zip(segment_names, segment_durations))),
        'current_note': current_note,
        'segment_notes': segment_notes,
        # Segment data
        'scorecards': scorecards,
        'week_entries': week_entries,
        'rocks': rocks,
        'rock_quarter': f'Q{q} {y}',
        'issues': issues,
        'todos': todos,
        'segue_entries': segue_entries,
        'my_segue': my_segue,
        'segue_form': SegueEntryForm(instance=my_segue),
        'headlines': headlines,
        'headline_form': HeadlineForm(terms=terms),
        'ratings': ratings,
        'my_rating': my_rating,
        'rating_form': MeetingRatingForm(instance=my_rating, terms=terms),
        'cascading_form': CascadingMessagesForm(instance=meeting, terms=terms),
        'avg_rating': avg_rating,
        'new_todos': new_todos,
    }


# ---------------------------------------------------------------------------
# Meeting list / create
# ---------------------------------------------------------------------------

class MeetingListView(LoginRequiredMixin, View):
    template_name = 'meetings/meeting_list.html'

    def get(self, request):
        team = get_active_team(request)
        terms = get_terms(request)
        if not team:
            messages.warning(
                request,
                f'{terms.get("meeting", plural=True)} belong to a team, and your account '
                f'is not on one yet. An admin of your organisation can add you to a team.',
            )
            return redirect('home')

        scope = get_meetings_scope(request)
        visible_teams = list(get_visible_teams(request))
        scoped_teams = visible_teams if scope == SCOPE_ALL else [team]
        meetings = list(
            Meeting.objects
            .filter(team__in=scoped_teams)
            .select_related('team')
            .order_by('-scheduled_date')
        )
        for meeting in meetings:
            meeting.segment_label = resolve_agenda(meeting.agenda, terms)[meeting.current_segment]['name']
            meeting.can_change = meeting.can_be_changed_by(request.user)

        other_team_counts = []
        if scope != SCOPE_ALL:
            other_team_counts = count_other_teams(Meeting.objects.all(), team, visible_teams)

        teams_meetings = [
            (t, [m for m in meetings if m.team_id == t.pk]) for t in scoped_teams
        ]
        teams_meetings = [(t, ms) for t, ms in teams_meetings if ms]

        return render(request, self.template_name, {
            'meetings': meetings,
            'org': team.organization,
            'scope': scope,
            'active_team': team,
            'visible_teams': visible_teams,
            'teams_meetings': teams_meetings,
            'other_team_counts': other_team_counts,
            'other_meetings_total': sum(n for _, n in other_team_counts),
            'other_teams_summary': summarise_other_teams(other_team_counts),
        })


class MeetingCreateView(LoginRequiredMixin, View):
    template_name = 'meetings/meeting_form.html'

    def get(self, request):
        org = _get_org(request)
        if not org:
            return redirect('accounts:org_setup')
        form = MeetingCreateForm(org=org)
        return render(request, self.template_name, {'form': form})

    def post(self, request):
        org = _get_org(request)
        if not org:
            return redirect('accounts:org_setup')
        form = MeetingCreateForm(request.POST, org=org)
        if form.is_valid():
            meeting = form.save(commit=False)
            meeting.created_by = request.user
            meeting.save()
            messages.success(request, f'{get_terms(request).meeting} scheduled for {meeting.scheduled_date}.')
            return redirect('meetings:detail', pk=meeting.pk)
        return render(request, self.template_name, {'form': form})


def _get_changeable_meeting(request, pk):
    """The scheduled meeting ``pk`` in the active organisation, if the user may change it.

    Returns ``(meeting, None)``, or ``(None, response)`` when the meeting has
    already started and the user should be sent back to it.
    """
    org = _get_org(request)
    if not org:
        return None, redirect('accounts:org_setup')
    meeting = get_object_or_404(Meeting.objects.select_related('team'), pk=pk, team__organization=org)
    if not meeting.is_scheduled:
        word = get_terms(request).get('meeting', lower=True)
        messages.warning(
            request,
            f'This {word} has already started, so it can no longer be changed or deleted. '
            f'Nothing was changed.',
        )
        return None, redirect('meetings:detail', pk=pk)
    if not meeting.can_be_changed_by(request.user):
        raise PermissionDenied
    return meeting, None


class MeetingUpdateView(LoginRequiredMixin, View):
    """Change the team or date of a meeting that has not started."""
    template_name = 'meetings/meeting_form.html'

    def get(self, request, pk):
        meeting, response = _get_changeable_meeting(request, pk)
        if response:
            return response
        form = MeetingCreateForm(instance=meeting, org=meeting.team.organization)
        return render(request, self.template_name, {'form': form, 'meeting': meeting})

    def post(self, request, pk):
        meeting, response = _get_changeable_meeting(request, pk)
        if response:
            return response
        form = MeetingCreateForm(request.POST, instance=meeting, org=meeting.team.organization)
        if form.is_valid():
            meeting = form.save()
            messages.success(request, f'{get_terms(request).meeting} updated: {meeting.team.name}, {meeting.scheduled_date}.')
            return redirect('meetings:list')
        # A failed form leaves the rejected values on form.instance; reload so
        # the heading and Cancel link still describe the saved meeting.
        meeting = Meeting.objects.select_related('team').get(pk=pk)
        return render(request, self.template_name, {'form': form, 'meeting': meeting})


class MeetingDeleteView(LoginRequiredMixin, View):
    """Delete a meeting that has not started."""
    template_name = 'meetings/meeting_confirm_delete.html'

    def get(self, request, pk):
        meeting, response = _get_changeable_meeting(request, pk)
        if response:
            return response
        return render(request, self.template_name, {'meeting': meeting})

    def post(self, request, pk):
        meeting, response = _get_changeable_meeting(request, pk)
        if response:
            return response
        label = f'{meeting.team.name}, {meeting.scheduled_date}'
        meeting.delete()
        messages.success(request, f'{get_terms(request).meeting} deleted ({label}).')
        return redirect('meetings:list')


# ---------------------------------------------------------------------------
# Meeting runner
# ---------------------------------------------------------------------------

class MeetingDetailView(LoginRequiredMixin, View):
    template_name = 'meetings/meeting_detail.html'

    def _get_meeting(self, request, pk):
        org = _get_org(request)
        if not org:
            return None, None
        meeting = get_object_or_404(Meeting, pk=pk, team__organization=org)
        return meeting, org

    def get(self, request, pk):
        meeting, org = self._get_meeting(request, pk)
        if not org:
            return redirect('accounts:org_setup')
        ctx = _build_runner_context(meeting, request.user, get_terms(request))
        ctx['can_change'] = meeting.can_be_changed_by(request.user)
        return render(request, self.template_name, ctx)


class MeetingPrintView(LoginRequiredMixin, View):
    """Print-friendly export of a completed meeting's notes and summary."""
    template_name = 'meetings/meeting_print.html'

    def get(self, request, pk):
        org = _get_org(request)
        if not org:
            return redirect('accounts:org_setup')
        meeting = get_object_or_404(Meeting, pk=pk, team__organization=org)
        if not meeting.is_complete:
            word = get_terms(request).get('meeting', lower=True)
            messages.warning(
                request,
                f'The notes can be exported once the {word} is finished, and this one is not '
                f'finished yet. Run it to the end below, then export the notes again.',
            )
            return redirect('meetings:detail', pk=pk)
        ctx = _build_runner_context(meeting, request.user, get_terms(request))
        return render(request, self.template_name, ctx)


class MeetingStartView(LoginRequiredMixin, View):
    def post(self, request, pk):
        org = _get_org(request)
        if not org:
            return redirect('accounts:org_setup')
        meeting = get_object_or_404(Meeting, pk=pk, team__organization=org)
        if meeting.is_scheduled:
            meeting.start()
            word = get_terms(request).meeting
            messages.success(request, f"{word} started! Good luck — you've got 90 minutes.")
        return redirect('meetings:detail', pk=pk)


class MeetingAdvanceView(LoginRequiredMixin, View):
    """Advance to the next segment."""

    def post(self, request, pk):
        org = _get_org(request)
        if not org:
            return redirect('accounts:org_setup')
        meeting = get_object_or_404(Meeting, pk=pk, team__organization=org)
        if meeting.is_active and not meeting.is_last_segment:
            meeting.advance()
        return redirect('meetings:detail', pk=pk)


class MeetingCompleteView(LoginRequiredMixin, View):
    """Save cascading messages and mark complete."""

    def post(self, request, pk):
        org = _get_org(request)
        if not org:
            return redirect('accounts:org_setup')
        meeting = get_object_or_404(Meeting, pk=pk, team__organization=org)
        if meeting.is_active:
            cascading = request.POST.get('cascading_messages', '')
            meeting.complete(cascading_messages=cascading)
            messages.success(request, f'{get_terms(request).meeting} completed! Great work.')
        return redirect('meetings:detail', pk=pk)


# ---------------------------------------------------------------------------
# Segue
# ---------------------------------------------------------------------------

class SegueAddView(LoginRequiredMixin, View):
    def post(self, request, pk):
        org = _get_org(request)
        if not org:
            return redirect('accounts:org_setup')
        meeting = get_object_or_404(Meeting, pk=pk, team__organization=org)
        entry, _ = SegueEntry.objects.get_or_create(meeting=meeting, participant=request.user)
        form = SegueEntryForm(request.POST, instance=entry)
        if form.is_valid():
            form.save()
            messages.success(request, f'{get_terms(request).segue} entry saved.')
        return redirect('meetings:detail', pk=pk)


# ---------------------------------------------------------------------------
# Headlines
# ---------------------------------------------------------------------------

class HeadlineAddView(LoginRequiredMixin, View):
    def post(self, request, pk):
        org = _get_org(request)
        if not org:
            return redirect('accounts:org_setup')
        meeting = get_object_or_404(Meeting, pk=pk, team__organization=org)
        form = HeadlineForm(request.POST)
        if form.is_valid():
            h = form.save(commit=False)
            h.meeting = meeting
            h.author = request.user
            h.save()
            messages.success(request, f'{get_terms(request).headline} added.')
        return redirect('meetings:detail', pk=pk)


class HeadlineEscalateView(LoginRequiredMixin, View):
    def post(self, request, pk, hpk):
        org = _get_org(request)
        if not org:
            return redirect('accounts:org_setup')
        meeting = get_object_or_404(Meeting, pk=pk, team__organization=org)
        headline = get_object_or_404(Headline, pk=hpk, meeting=meeting)
        if not headline.escalated_issue:
            from apps.issues.models import Issue, IssueActivity
            issue = Issue.objects.create(
                title=headline.text[:150],
                originating_team=meeting.team,
                issue_type=Issue.TYPE_SHORT_TERM,
                created_by=headline.author or request.user,
                status=Issue.STATUS_OPEN,
            )
            terms = get_terms(request)
            IssueActivity.objects.create(
                issue=issue,
                actor=request.user,
                action=IssueActivity.ACTION_CREATED,
                notes=(
                    f'Escalated from {terms.meeting} {terms.get("headline", lower=True)} '
                    f'on {meeting.scheduled_date}'
                ),
            )
            headline.escalated_issue = issue
            headline.save(update_fields=['escalated_issue'])
            messages.success(request, f'{terms.headline} escalated to {terms.issues}.')
        return redirect('meetings:detail', pk=pk)


# ---------------------------------------------------------------------------
# Rating
# ---------------------------------------------------------------------------

class MeetingRateView(LoginRequiredMixin, View):
    def post(self, request, pk):
        org = _get_org(request)
        if not org:
            return redirect('accounts:org_setup')
        meeting = get_object_or_404(Meeting, pk=pk, team__organization=org)
        existing = MeetingRating.objects.filter(meeting=meeting, participant=request.user).first()
        form = MeetingRatingForm(request.POST, instance=existing)
        if form.is_valid():
            rating = form.save(commit=False)
            rating.meeting = meeting
            rating.participant = request.user
            rating.save()
            messages.success(request, f'Rating saved: {rating.score}/10')
        return redirect('meetings:detail', pk=pk)


# ---------------------------------------------------------------------------
# Meeting notes
# ---------------------------------------------------------------------------

class MeetingNoteSaveView(LoginRequiredMixin, View):
    """POST: create or update the notes block for the current segment."""

    def post(self, request, pk):
        org = _get_org(request)
        if not org:
            return redirect('accounts:org_setup')
        meeting = get_object_or_404(Meeting, pk=pk, team__organization=org)
        if not meeting.is_active:
            return redirect('meetings:detail', pk=pk)
        text = request.POST.get('notes', '').strip()
        if text:
            MeetingNote.objects.update_or_create(
                meeting=meeting,
                segment=meeting.current_segment,
                defaults={'text': text, 'updated_by': request.user},
            )
        else:
            MeetingNote.objects.filter(meeting=meeting, segment=meeting.current_segment).delete()
        return redirect('meetings:detail', pk=pk)
