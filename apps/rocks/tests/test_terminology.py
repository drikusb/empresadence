from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from apps.accounts.models import Membership, Organization, OrganizationDomain, Team
from apps.issues.models import Issue
from apps.rocks.forms import RockDependencyForm, RockForm
from apps.rocks.models import Rock

HARBOUR = 'harbour.example.test'
SALTMARSH = 'saltmarsh.example.test'

# Distinct from the shipped defaults ('Priority', 'Step') so the default-host
# test below can tell "customised" apart from "just happens to match the default."
PRIORITIES = {
    'rock': 'Objective', 'rocks': 'Objectives',
    'milestone': 'Phase', 'milestones': 'Phases',
}


def make_org(name, hostname, terminology=None):
    """An organisation on its own host, with one team and one member on that team."""
    org = Organization.objects.create(name=name, terminology=terminology or {})
    OrganizationDomain.objects.create(organization=org, hostname=hostname)
    team = Team.objects.create(organization=org, name=f'{name} Team')
    user = User.objects.create_user(username=f'{name.lower()}-member', password='pw')
    Membership.objects.create(user=user, organization=org)
    user.profile.teams.add(team)
    return org, team, user


def make_rock(team, owner, title):
    quarter, year = Rock.current_quarter(), Rock.current_year()
    return Rock.objects.create(
        title=title, owner=owner, team=team, quarter=quarter, year=year,
        due_date=Rock.quarter_end_date(quarter, year),
    )


@override_settings(ALLOWED_HOSTS=['testserver', HARBOUR, SALTMARSH])
class RockTerminologyTest(TestCase):
    """The Rocks pages use the words the organisation chose."""

    def setUp(self):
        self.org, self.team, self.user = make_org('Harbour Lights', HARBOUR, PRIORITIES)
        self.rock = make_rock(self.team, self.user, 'Launch the beta')
        self.other_rock = make_rock(self.team, self.user, 'Hire a designer')

        self.default_org, self.default_team, self.default_user = make_org('Saltmarsh', SALTMARSH)
        self.default_rock = make_rock(self.default_team, self.default_user, 'Open the shop')
        make_rock(self.default_team, self.default_user, 'Close the books')

        self.quarter_label = f'Q{Rock.current_quarter()} {Rock.current_year()}'

    def get(self, path, host=HARBOUR):
        return self.client.get(path, HTTP_HOST=host)

    def test_list_page_uses_the_organisations_words(self):
        self.client.force_login(self.user)
        resp = self.get('/rocks/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(
            resp,
            '<h1 class="h3 mb-0"><i class="bi bi-gem me-2 text-success"></i>Objectives</h1>',
            html=True,
        )
        self.assertContains(
            resp,
            f'<title>Objectives — {self.quarter_label} — {self.org.get_display_name()}</title>',
            html=True,
        )
        self.assertContains(resp, '2 Objectives')
        self.assertContains(resp, 'New Objective')
        self.assertContains(resp, 'We recommend 3–7 Objectives per team')
        self.assertNotContains(resp, 'Rocks')
        self.assertNotContains(resp, 'New Rock')

    def test_count_line_uses_the_singular_for_one(self):
        self.other_rock.delete()
        self.client.force_login(self.user)
        resp = self.get('/rocks/')
        self.assertContains(resp, '1 Objective')
        self.assertNotContains(resp, '1 Objectives')

    def test_empty_list_uses_the_organisations_words(self):
        Rock.objects.filter(team=self.team).delete()
        self.client.force_login(self.user)
        resp = self.get('/rocks/')
        self.assertContains(resp, f'No Objectives for {self.quarter_label}')
        self.assertContains(resp, 'Create first Objective')

    def test_empty_list_across_all_teams_uses_the_organisations_words(self):
        Rock.objects.filter(team=self.team).delete()
        self.client.force_login(self.user)
        resp = self.get('/rocks/?scope=all')
        self.assertContains(
            resp, f'No Objectives for {self.quarter_label} on any of your teams.'
        )
        self.assertContains(resp, 'Create first Objective')
        self.assertNotContains(resp, 'No Rocks')

    def test_archive_page_uses_the_organisations_words(self):
        self.client.force_login(self.user)
        resp = self.get('/rocks/archive/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Total Objectives')
        self.assertContains(resp, '0 of 2 Objectives completed')
        self.assertContains(resp, '2 Objectives')
        self.assertNotContains(resp, 'Rocks')

    def test_create_page_uses_the_organisations_words(self):
        self.client.force_login(self.user)
        resp = self.get('/rocks/new/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'New Objective')
        self.assertContains(resp, 'Create Objective')
        self.assertContains(resp, 'Parent Objective')
        self.assertContains(resp, '— None (top-level Objective) —')
        self.assertContains(
            resp, f'<title>Create Objective — {self.org.get_display_name()}</title>', html=True
        )
        self.assertNotContains(resp, 'Create Rock')

    def test_creating_a_rock_reports_in_the_organisations_words(self):
        self.client.force_login(self.user)
        resp = self.client.post('/rocks/new/', {
            'title': 'Ship the thing',
            'description': '',
            'owner': self.user.pk,
            'quarter': Rock.current_quarter(),
            'year': Rock.current_year(),
            'due_date': Rock.quarter_end_date(Rock.current_quarter(), Rock.current_year()),
        }, HTTP_HOST=HARBOUR, follow=True)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Objective &quot;Ship the thing&quot; created.')
        self.assertNotContains(resp, 'Rock &quot;Ship the thing&quot; created.')

    def test_detail_page_milestone_section_uses_the_organisations_words(self):
        self.client.force_login(self.user)
        resp = self.get(f'/rocks/{self.rock.pk}/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, '<i class="bi bi-flag me-1"></i>Phases')
        self.assertContains(resp, 'placeholder="New phase…"')
        self.assertContains(resp, '— Select Objective —')
        self.assertNotContains(resp, 'Milestone')
        self.assertNotContains(resp, 'Add a milestone')

    def test_no_article_is_placed_in_front_of_a_configurable_word(self):
        # 'a' or 'an' cannot be right for every word an organisation may choose:
        # the defaults gave 'Select an Blocker', a rename gave 'Select a Objective'.
        Issue.objects.create(title='Supplier is late', originating_team=self.team, created_by=self.user)
        Issue.objects.create(
            title='Till keeps freezing', originating_team=self.default_team, created_by=self.default_user,
        )
        for user, host, rock, expected in [
            (self.user, HARBOUR, self.rock, ['— Select Objective —', '— Select Blocker —', 'New phase…']),
            (self.default_user, SALTMARSH, self.default_rock,
             ['— Select Priority —', '— Select Blocker —', 'New step…']),
        ]:
            self.client.force_login(user)
            resp = self.get(f'/rocks/{rock.pk}/', host=host)
            self.assertEqual(resp.status_code, 200)
            for text in expected:
                with self.subTest(host=host, text=text):
                    self.assertContains(resp, text)
            for text in [
                'Select a Objective', 'Select a Priority', 'Select an Blocker',
                'Add a phase', 'Add a step',
            ]:
                with self.subTest(host=host, text=text):
                    self.assertNotContains(resp, text)

    def test_milestone_messages_use_the_organisations_words(self):
        self.client.force_login(self.user)
        resp = self.client.post(
            f'/rocks/{self.rock.pk}/milestones/add/', {'title': 'Write the brief'},
            HTTP_HOST=HARBOUR, follow=True,
        )
        self.assertContains(resp, 'Phase added.')
        self.assertNotContains(resp, 'Milestone added.')
        resp = self.client.post(
            f'/rocks/{self.rock.pk}/milestones/add/', {'title': ''},
            HTTP_HOST=HARBOUR, follow=True,
        )
        self.assertContains(resp, 'The phase was not added because it has no title.')

    def test_delete_page_uses_the_organisations_words(self):
        self.client.force_login(self.user)
        resp = self.get(f'/rocks/{self.rock.pk}/delete/')
        self.assertContains(resp, 'Delete Objective?')
        self.assertContains(
            resp, f'<title>Delete Objective — {self.org.get_display_name()}</title>', html=True
        )
        resp = self.client.post(f'/rocks/{self.rock.pk}/delete/', HTTP_HOST=HARBOUR, follow=True)
        self.assertContains(resp, 'Objective &quot;Launch the beta&quot; deleted.')

    def test_default_host_shows_the_generic_words(self):
        self.client.force_login(self.default_user)
        resp = self.get('/rocks/', host=SALTMARSH)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(
            resp,
            '<h1 class="h3 mb-0"><i class="bi bi-gem me-2 text-success"></i>Priorities</h1>',
            html=True,
        )
        self.assertContains(resp, '2 Priorities')
        self.assertContains(resp, 'New Priority')
        self.assertNotContains(resp, 'Objectiv')
        resp = self.get(f'/rocks/{Rock.objects.filter(team=self.default_team).first().pk}/', host=SALTMARSH)
        self.assertContains(resp, '<i class="bi bi-flag me-1"></i>Steps')

    def test_company_wide_lines_use_the_organisations_words(self):
        Membership.objects.filter(user=self.user).update(role=Membership.ROLE_ADMIN)
        self.rock.is_company_rock = True
        self.rock.save()
        self.client.force_login(self.user)

        resp = self.get('/rocks/')
        self.assertContains(resp, 'title="Company Objective, shown on the Vision and Delivery Board"')
        resp = self.get(f'/rocks/{self.rock.pk}/')
        self.assertContains(resp, 'Company Objective')
        self.assertNotContains(resp, 'Company Rock')
        resp = self.get('/rocks/new/')
        self.assertContains(resp, 'Company-wide Objective')
        self.assertContains(resp, "Shows this Objective on the Vision and Delivery Board, instead of just this team's Objective list.")
        self.assertNotContains(resp, 'Company-wide Rock')

    def test_child_rock_tooltip_uses_the_organisations_words(self):
        child = make_rock(self.team, self.user, 'Write the beta announcement')
        child.parent_rock = self.rock
        child.save()
        self.client.force_login(self.user)

        resp = self.get('/rocks/')
        self.assertContains(resp, 'title="Has child Objectives"')
        self.assertNotContains(resp, 'Has child Rocks')


class RockFormTerminologyTest(TestCase):
    """Form placeholders and labels come from the team's organisation."""

    def setUp(self):
        self.org, self.team, self.user = make_org('Harbour Lights', HARBOUR, PRIORITIES)
        self.rock = make_rock(self.team, self.user, 'Launch the beta')

    def test_rock_form_uses_the_teams_organisation_words(self):
        form = RockForm(team=self.team)
        self.assertEqual(
            form.fields['title'].widget.attrs['placeholder'],
            'What is this Objective? Keep it concise.',
        )
        self.assertEqual(form.fields['parent_rock'].empty_label, '— None (top-level Objective) —')

    def test_company_wide_form_messages_use_the_organisations_words(self):
        Membership.objects.filter(user=self.user).update(role=Membership.ROLE_ADMIN)
        form = RockForm(team=self.team, user=self.user)
        self.assertEqual(
            form.fields['confirm_demote_children'].label,
            "Also remove company-wide status from this Objective's company-wide child Objectives",
        )

        self.rock.is_company_rock = True
        self.rock.save()
        child = make_rock(self.team, self.user, 'Ship the beta')
        child.parent_rock = self.rock
        child.is_company_rock = True
        child.save()
        form = RockForm(
            data={
                'title': self.rock.title, 'owner': self.user.pk, 'quarter': self.rock.quarter,
                'year': self.rock.year, 'due_date': self.rock.due_date,
            },
            instance=self.rock, team=self.team, user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn(
            'This has not been saved yet. '
            'Demoting this Objective will also remove company-wide status from 1 child Objective: '
            'Ship the beta. Check "Also remove company-wide status from this Objective’s '
            'company-wide child Objectives" below and save again to confirm.',
            form.non_field_errors(),
        )

        other = make_rock(self.team, self.user, 'Plain parent')
        form = RockForm(
            data={
                'title': 'Needs a company parent', 'owner': self.user.pk, 'quarter': other.quarter,
                'year': other.year, 'due_date': other.due_date,
                'parent_rock': other.pk, 'is_company_rock': 'on',
            },
            team=self.team, user=self.user,
        )
        self.assertFalse(form.is_valid())
        self.assertIn(
            'A company-wide Objective needs a company-wide parent, or no parent '
            'at all. Choose a company-wide parent or clear this field, then save again.',
            form.errors['parent_rock'],
        )

    def test_rock_form_without_a_team_uses_the_defaults(self):
        form = RockForm()
        self.assertEqual(
            form.fields['title'].widget.attrs['placeholder'],
            'What is this Priority? Keep it concise.',
        )
        self.assertEqual(form.fields['parent_rock'].empty_label, '— None (top-level Priority) —')

    def test_dependency_form_uses_the_rocks_organisation_words(self):
        form = RockDependencyForm(rock=self.rock)
        self.assertEqual(
            form.fields['description'].widget.attrs['placeholder'],
            'Why does this Objective depend on the other? (optional)',
        )
        self.assertEqual(
            RockDependencyForm().fields['description'].widget.attrs['placeholder'],
            'Why does this Priority depend on the other? (optional)',
        )
