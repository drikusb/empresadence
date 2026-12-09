from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import View, CreateView, UpdateView, DeleteView, TemplateView
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy, reverse
from django.contrib import messages

from .models import VTO, VTOCoreValue, VTOSection, VTOSectionHistory
from .forms import VTOSectionForm, VTOCoreValueForm
from .structure import section_specs_for, structure_for
from apps.accounts.scoping import OrgScopedMixin, get_active_org
from apps.accounts.terminology import get_terms
from apps.rocks.models import Rock


def _get_vto(request):
    org = get_active_org(request)
    if not org:
        return None
    return VTO.for_org(org)


def _current_rocks(org):
    from apps.rocks.models import Rock
    q, y = Rock.current_quarter(), Rock.current_year()
    return (
        Rock.objects
        .filter(team__organization=org, quarter=q, year=y, is_company_rock=True,
                is_private=False,
                status__in=[Rock.STATUS_ON_TRACK, Rock.STATUS_OFF_TRACK])
        .select_related('owner', 'team')
        .order_by('team__name', 'title')
    )


def _long_term_issues(org):
    from apps.issues.models import Issue
    return (
        Issue.objects
        .filter(originating_team__organization=org,
                issue_type=Issue.TYPE_LONG_TERM, is_company_issue=True,
                status__in=[Issue.STATUS_OPEN, Issue.STATUS_IN_IDS])
        .select_related('originating_team')
        .order_by('target_year', 'target_quarter', 'title')
    )


def _side_by_side_rows(entries):
    """Group consecutive half-width sections into rows, so they render side by side.

    Everything else gets a row to itself. Doing it here keeps the templates to
    a plain nested loop.
    """
    rows, pending = [], []
    for entry in entries:
        if entry['spec'].half_width:
            pending.append(entry)
            if len(pending) == 2:
                rows.append(pending)
                pending = []
            continue
        if pending:
            rows.append(pending)
            pending = []
        rows.append([entry])
    if pending:
        rows.append(pending)
    return rows


def _build_context(vto, org):
    """Build the full vision-document context shared by the detail and print views.

    ``pages`` is the organisation's own structure (or the shipped default) with
    each section's stored content attached, so both templates render any
    structure through the same markup.
    """
    stored = {s.key: s for s in vto.sections.select_related('last_edited_by')}
    pages = [
        {
            'label': page.label,
            'icon': page.icon,
            'groups': [
                {
                    'label': group.label,
                    'hint': group.hint,
                    'rows': _side_by_side_rows([
                        {'spec': spec, 'section': stored.get(spec.key)}
                        for spec in group.sections
                    ]),
                }
                for group in page.groups
            ],
        }
        for page in structure_for(org)
    ]
    return {
        'vto': vto,
        'core_values': vto.core_values.all(),
        'sections': stored,
        'pages': pages,
        'rocks': _current_rocks(org),
        'long_term_issues': _long_term_issues(org),
        'rock_quarter': f'Q{Rock.current_quarter()} {Rock.current_year()}',
    }


# ---------------------------------------------------------------------------
# VTO detail
# ---------------------------------------------------------------------------

class VTODetailView(LoginRequiredMixin, View):
    template_name = 'vision/vision_detail.html'

    def get(self, request):
        org = get_active_org(request)
        if not org:
            messages.warning(
                request,
                'This page needs an organisation, and your account is not in one yet. '
                'Ask an admin of your organisation to invite you.',
            )
            return redirect('accounts:org_setup')
        vto = VTO.for_org(org)
        ctx = _build_context(vto, org)
        return render(request, self.template_name, ctx)


class VTOPrintView(LoginRequiredMixin, View):
    template_name = 'vision/vision_print.html'

    def get(self, request):
        org = get_active_org(request)
        if not org:
            return redirect('accounts:org_setup')
        vto = VTO.for_org(org)
        ctx = _build_context(vto, org)
        return render(request, self.template_name, ctx)


# ---------------------------------------------------------------------------
# Section editing
# ---------------------------------------------------------------------------

class VTOSectionEditView(LoginRequiredMixin, View):
    template_name = 'vision/section_edit.html'

    def _get_or_create_section(self, vto, key):
        section, _ = VTOSection.objects.get_or_create(vto=vto, key=key)
        return section

    def get(self, request, key):
        org = get_active_org(request)
        spec = section_specs_for(org).get(key)
        if spec is None:
            messages.error(
                request,
                'That section could not be found, so nothing was changed. It may have been '
                'removed. Choose a section below to edit it.',
            )
            return redirect('vision:detail')
        vto = _get_vto(request)
        if not vto:
            return redirect('accounts:org_setup')
        section = self._get_or_create_section(vto, key)
        form = VTOSectionForm(initial={'content': section.content}, spec=spec)
        history = section.history.select_related('edited_by')[:5]
        return render(request, self.template_name, {
            'vto': vto, 'section': section, 'form': form,
            'key': key, 'label': spec.edit_label,
            'history': history,
        })

    def post(self, request, key):
        org = get_active_org(request)
        spec = section_specs_for(org).get(key)
        if spec is None:
            return redirect('vision:detail')
        vto = _get_vto(request)
        if not vto:
            return redirect('accounts:org_setup')
        section = self._get_or_create_section(vto, key)
        form = VTOSectionForm(request.POST, spec=spec)
        if form.is_valid():
            section.save_content(form.cleaned_data['content'], request.user)
            messages.success(request, f'"{spec.edit_label}" updated.')
            return redirect('vision:detail')
        history = section.history.select_related('edited_by')[:5]
        return render(request, self.template_name, {
            'vto': vto, 'section': section, 'form': form,
            'key': key, 'label': spec.edit_label,
            'history': history,
        })


# ---------------------------------------------------------------------------
# Core Values CRUD
# ---------------------------------------------------------------------------

class CoreValueCreateView(LoginRequiredMixin, View):
    template_name = 'vision/core_value_form.html'

    def get(self, request):
        return render(request, self.template_name, {
            'form': VTOCoreValueForm(),
            'action': 'Add',
        })

    def post(self, request):
        vto = _get_vto(request)
        if not vto:
            return redirect('accounts:org_setup')
        form = VTOCoreValueForm(request.POST)
        if form.is_valid():
            cv = form.save(commit=False)
            cv.vto = vto
            cv.save()
            terms = get_terms(request)
            messages.success(request, f'{terms.core_value} "{cv.name}" added.')
            return redirect('vision:detail')
        return render(request, self.template_name, {'form': form, 'action': 'Add'})


class CoreValueUpdateView(LoginRequiredMixin, OrgScopedMixin, UpdateView):
    model = VTOCoreValue
    org_lookup = 'vto__organization'
    form_class = VTOCoreValueForm
    template_name = 'vision/core_value_form.html'
    success_url = reverse_lazy('vision:detail')

    def form_valid(self, form):
        terms = get_terms(self.request)
        messages.success(self.request, f'{terms.core_value} "{form.instance.name}" updated.')
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['action'] = 'Edit'
        return ctx


class CoreValueDeleteView(LoginRequiredMixin, OrgScopedMixin, DeleteView):
    model = VTOCoreValue
    org_lookup = 'vto__organization'
    template_name = 'vision/core_value_confirm_delete.html'
    success_url = reverse_lazy('vision:detail')

    def form_valid(self, form):
        terms = get_terms(self.request)
        messages.success(self.request, f'{terms.core_value} "{self.object.name}" removed.')
        return super().form_valid(form)
