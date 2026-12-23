from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from apps.accounts.models import Membership, Organization, OrganizationDomain, Team
from apps.meetings.models import Meeting
from apps.rocks.models import Rock
from apps.todos.models import ToDo
from apps.vision.models import VisionPage, VisionSectionGroup

HOSTS = ['testserver', 'harbour.example.test', 'saltmarsh.example.test']
HARBOUR = 'harbour.example.test'
SALTMARSH = 'saltmarsh.example.test'

RENAMED = {
    'meeting': 'Weekly Meeting', 'meetings': 'Weekly Meetings',
    'headline': 'Update', 'headlines': 'Updates',
    'seat': 'Role', 'seats': 'Roles',
    'todo': 'Action', 'todos': 'Actions',
    # Distinct from the shipped default ('Priority') so the default-host test
    # below can tell "customised" apart from "just happens to match the default."
    'rock': 'Objective', 'rocks': 'Objectives',
}


@override_settings(ALLOWED_HOSTS=HOSTS)
class HomeAndSearchTerminologyTest(TestCase):
    """The dashboard cards and search page use the organisation's words for the modules."""

    def setUp(self):
        self.harbour = Organization.objects.create(name='Harbour Lights', terminology=RENAMED)
        OrganizationDomain.objects.create(organization=self.harbour, hostname=HARBOUR)
        self.saltmarsh = Organization.objects.create(name='Saltmarsh Sailing')
        OrganizationDomain.objects.create(organization=self.saltmarsh, hostname=SALTMARSH)
        self.user = User.objects.create_user(username='homeuser', password='pw')
        self.harbour_team = Team.objects.create(organization=self.harbour, name='Harbour Lights Team')
        self.saltmarsh_team = Team.objects.create(organization=self.saltmarsh, name='Saltmarsh Team')
        for org, team in ((self.harbour, self.harbour_team), (self.saltmarsh, self.saltmarsh_team)):
            Membership.objects.create(user=self.user, organization=org)
            self.user.profile.teams.add(team)
        self.client.force_login(self.user)

    def test_dashboard_cards_use_the_organisations_words(self):
        resp = self.client.get('/', HTTP_HOST=HARBOUR)
        for label in [
            'Weekly Meetings</h5>', 'Objectives</h5>', 'Actions</h5>',
            'View Objectives', 'View Actions', 'Open actions',
            '1-Year Plan, Objectives, and Blockers List.',
        ]:
            with self.subTest(label=label):
                self.assertContains(resp, label)
        for label in [
            'Level 10 Meetings</h5>', 'Rocks</h5>', 'To-Dos</h5>', 'View Rocks', 'View To-Dos',
            'Plan, Rocks, and Issues List.',
        ]:
            with self.subTest(label=label):
                self.assertNotContains(resp, label)

    def test_meeting_card_without_a_meeting_uses_the_organisations_words(self):
        resp = self.client.get('/', HTTP_HOST=HARBOUR)
        self.assertContains(resp, 'No upcoming weekly meetings scheduled.')
        self.assertContains(resp, 'bi-plus me-1"></i>Schedule Weekly Meeting')
        self.assertNotContains(resp, 'No upcoming meetings scheduled.')
        self.assertNotContains(resp, 'Schedule Meeting')

    def test_meeting_card_with_a_scheduled_meeting_uses_the_organisations_words(self):
        Meeting.objects.create(team=self.harbour_team, scheduled_date=date.today())
        resp = self.client.get('/', HTTP_HOST=HARBOUR)
        self.assertContains(resp, 'Next weekly meeting')
        self.assertContains(resp, 'bi-calendar-check me-1"></i>View Weekly Meeting')
        self.assertNotContains(resp, 'Next meeting')
        self.assertNotContains(resp, 'View Meeting')

    def test_dashboard_keeps_the_descriptive_subtitles(self):
        resp = self.client.get('/', HTTP_HOST=HARBOUR)
        for text in [
            'Quarterly priorities', 'Weekly 90-minute rhythm', 'Problem, Solve, Resolve',
            'Weekly action items', 'Right people, right roles', 'Long-term vision and plan',
        ]:
            with self.subTest(text=text):
                self.assertContains(resp, text)

    def test_chart_card_uses_the_organisations_words_for_seats_and_the_chart(self):
        self.harbour.terminology = {
            **RENAMED, 'seat': 'Post', 'seats': 'Posts',
            'accountability_chart': 'Crew Map', 'accountability_charts': 'Crew Maps',
        }
        self.harbour.save()
        resp = self.client.get('/', HTTP_HOST=HARBOUR)
        for text in [
            'Right people, right posts', 'Map every post in your organisation',
            'See vacant posts instantly.', 'bi-people me-1"></i>View Crew Map',
        ]:
            with self.subTest(text=text):
                self.assertContains(resp, text)
        for text in ['right seats', 'every seat', 'vacant seats', 'View Chart']:
            with self.subTest(text=text):
                self.assertNotContains(resp, text)

    def test_vision_card_lists_the_default_structure(self):
        resp = self.client.get('/', HTTP_HOST=SALTMARSH)
        self.assertContains(
            resp,
            'Values, Purpose and Niche, Long-Range Target, Marketing Strategy, '
            'Mid-Range Picture, 1-Year Plan, Priorities, and Blockers List.',
        )

    def test_vision_card_lists_the_organisations_own_structure(self):
        page = VisionPage.objects.create(organization=self.harbour, label='Direction')
        VisionSectionGroup.objects.create(page=page, label='Why We Sail', order=0)
        VisionSectionGroup.objects.create(page=page, label='Five-Year Harbour', order=1)
        resp = self.client.get('/', HTTP_HOST=HARBOUR)
        self.assertContains(
            resp, 'Values, Why We Sail, Five-Year Harbour, Objectives, and Blockers List.',
        )
        for label in ['Purpose and Niche', 'Long-Range Target', 'Mid-Range Picture', '1-Year Plan']:
            with self.subTest(label=label):
                self.assertNotContains(resp, label)
        resp = self.client.get('/', HTTP_HOST=SALTMARSH)
        self.assertContains(resp, 'Purpose and Niche')
        self.assertNotContains(resp, 'Why We Sail')

    def test_empty_team_list_uses_the_organisations_words(self):
        Team.objects.filter(organization=self.harbour).delete()
        self.harbour.terminology = {**RENAMED, 'meeting': 'Huddle', 'meetings': 'Huddles'}
        self.harbour.save()
        resp = self.client.get('/teams/', HTTP_HOST=HARBOUR)
        self.assertContains(resp, 'start assigning Objectives and running huddles.')
        self.assertNotContains(resp, 'running meetings')

    def test_dashboard_shows_the_renamed_segment_of_an_active_meeting(self):
        meeting = Meeting.objects.create(team=self.harbour_team, scheduled_date=date.today())
        meeting.start()
        meeting.current_segment = 2
        meeting.save(update_fields=['current_segment'])
        resp = self.client.get('/', HTTP_HOST=HARBOUR)
        self.assertContains(resp, 'Segment: Objective Review')
        self.assertContains(resp, 'bi-play-fill me-1"></i>Rejoin Weekly Meeting')
        self.assertNotContains(resp, 'Rock Review')
        self.assertNotContains(resp, 'Rejoin Meeting')

    def test_search_placeholder_and_headings_use_the_organisations_words(self):
        Rock.objects.create(
            title='Harbour Lights launch', owner=self.user, team=self.harbour_team,
            quarter=1, year=2026, due_date=date(2026, 3, 31),
        )
        ToDo.objects.create(title='Harbour Lights follow-up', owner=self.user, team=self.harbour_team)
        resp = self.client.get('/search/?q=Harbour Lights', HTTP_HOST=HARBOUR)
        self.assertContains(resp, 'placeholder="Search objectives, blockers, actions…"')
        self.assertContains(resp, 'Objectives (1)')
        self.assertContains(resp, 'Actions (1)')
        self.assertNotContains(resp, 'Rocks (')
        self.assertNotContains(resp, 'To-Dos (')

    def test_default_host_shows_the_generic_words(self):
        resp = self.client.get('/', HTTP_HOST=SALTMARSH)
        for label in [
            'Weekly Meetings</h5>', 'Priorities</h5>', 'Actions</h5>',
            'View Priorities', 'View Actions',
            'No upcoming weekly meetings scheduled.', 'Schedule Weekly Meeting',
            '1-Year Plan, Priorities, and Blockers List.',
        ]:
            with self.subTest(label=label):
                self.assertContains(resp, label)
        self.assertNotContains(resp, 'Objective')

        Rock.objects.create(
            title='Saltmarsh launch', owner=self.user, team=self.saltmarsh_team,
            quarter=1, year=2026, due_date=date(2026, 3, 31),
        )
        resp = self.client.get('/search/?q=Saltmarsh', HTTP_HOST=SALTMARSH)
        self.assertContains(resp, 'placeholder="Search priorities, blockers, actions…"')
        self.assertContains(resp, 'Priorities (1)')
