from datetime import date
from importlib import import_module

from django.apps import apps as django_apps
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Membership, Organization, Team
from apps.accounts.terminology import Terms
from apps.issues.models import Issue, IssueActivity
from apps.rocks.models import Rock

WORDS = {
    'rock': 'Priority', 'rocks': 'Priorities',
    'issue': 'Blocker', 'issues': 'Blockers',
    'todo': 'Action', 'todos': 'Actions',
    'scorecard': 'Metrics Board', 'scorecards': 'Metrics Boards',
    'ids': 'PSR',
}


class ActivityWordingTest(TestCase):
    """Activity entries are written when shown, in the organisation's own words (#146)."""

    def setUp(self):
        self.org = Organization.objects.create(name='Wording Org', terminology=WORDS)
        self.team = Team.objects.create(organization=self.org, name='Wording Team')
        self.user = User.objects.create_user(username='wordinguser', password='pw')
        Membership.objects.create(user=self.user, organization=self.org, role=Membership.ROLE_ADMIN)
        self.user.profile.teams.add(self.team)
        self.issue = Issue.objects.create(
            title='Slow invoices', originating_team=self.team, created_by=self.user,
        )
        self.rock = Rock.objects.create(
            title='Faster billing', owner=self.user, team=self.team,
            quarter=1, year=2026, due_date=date(2026, 3, 31),
        )
        self.client.login(username='wordinguser', password='pw')

    def page(self):
        return self.client.get(f'/issues/{self.issue.pk}/')

    def test_linking_and_unlinking_use_the_organisations_word(self):
        self.client.post(f'/rocks/{self.rock.pk}/issues/link/', {'issue_id': self.issue.pk})
        self.client.post(f'/rocks/{self.rock.pk}/issues/unlink/', {'issue_id': self.issue.pk})
        linked, unlinked = IssueActivity.objects.order_by('pk')
        self.assertEqual(linked.notes, '')
        self.assertEqual(linked.data, {'kind': 'rock_linked', 'title': 'Faster billing'})
        resp = self.page()
        self.assertContains(resp, 'Priority Linked')
        self.assertContains(resp, 'Linked to Priority &quot;Faster billing&quot;.')
        self.assertContains(resp, 'Priority Unlinked')
        self.assertContains(resp, 'Unlinked from Priority &quot;Faster billing&quot;.')
        self.assertNotContains(resp, 'Rock')

    def test_a_status_change_shows_labels_and_not_stored_codes(self):
        self.client.post(f'/issues/{self.issue.pk}/status/', {'status': Issue.STATUS_IN_IDS})
        entry = IssueActivity.objects.get()
        self.assertEqual(entry.data, {'kind': 'status_changed', 'from': 'open', 'to': 'in_ids'})
        resp = self.page()
        self.assertContains(resp, 'Status changed from Open to In PSR.')
        self.assertNotContains(resp, 'in_ids')

    def test_dropping_records_the_change_and_no_fixed_sentence(self):
        resp = self.page()
        self.assertNotContains(resp, 'Issue dropped.')
        self.client.post(
            f'/issues/{self.issue.pk}/status/',
            {'status': Issue.STATUS_DROPPED, 'resolution_notes': ''},
        )
        entry = IssueActivity.objects.get()
        self.assertEqual(entry.action, IssueActivity.ACTION_DROPPED)
        self.assertContains(self.page(), 'Status changed from Open to Dropped.')

    def test_resolution_notes_are_shown_as_typed(self):
        self.client.post(
            f'/issues/{self.issue.pk}/status/',
            {'status': Issue.STATUS_RESOLVED, 'resolution_notes': 'Moved to weekly runs.'},
        )
        entry = IssueActivity.objects.get()
        self.assertEqual(entry.data, {})
        self.assertContains(self.page(), 'Moved to weekly runs.')

    def test_the_sentence_keeps_the_title_from_the_time(self):
        self.client.post(f'/rocks/{self.rock.pk}/issues/link/', {'issue_id': self.issue.pk})
        self.rock.title = 'Renamed since'
        self.rock.save()
        self.assertContains(self.page(), 'Linked to Priority &quot;Faster billing&quot;.')

    def test_a_later_change_of_terminology_is_followed(self):
        self.client.post(f'/rocks/{self.rock.pk}/issues/link/', {'issue_id': self.issue.pk})
        self.org.terminology = {**WORDS, 'rock': 'Goal', 'rocks': 'Goals'}
        self.org.save()
        self.assertContains(self.page(), 'Linked to Goal &quot;Faster billing&quot;.')

    def test_entries_from_other_pages_use_the_organisations_words(self):
        terms = Terms(WORDS)
        metric = IssueActivity(action=IssueActivity.ACTION_CREATED, data={
            'kind': IssueActivity.KIND_FROM_METRIC, 'name': 'Cash in bank',
        })
        todo = IssueActivity(action=IssueActivity.ACTION_CREATED, data={
            'kind': IssueActivity.KIND_FROM_TODO, 'title': 'Call the bank',
        })
        self.assertEqual(
            metric.describe(terms), 'Created from off-track Metrics Board metric "Cash in bank".',
        )
        self.assertEqual(
            todo.describe(terms), 'Created by escalating overdue Action "Call the bank".',
        )

    def test_an_entry_with_no_data_shows_its_notes(self):
        entry = IssueActivity(action=IssueActivity.ACTION_COMMENT, notes='Chased the supplier.')
        self.assertEqual(entry.describe(Terms(WORDS)), 'Chased the supplier.')
        self.assertEqual(entry.heading(Terms(WORDS)), 'Comment')

    def test_odd_data_is_shown_as_nothing_and_never_breaks_the_page(self):
        terms = Terms(WORDS)
        for data in (
            [], 'text', {'kind': 'status_changed', 'from': [], 'to': {}},
            {'kind': 'rock_linked', 'title': 7}, {'kind': 'no_such_kind'},
        ):
            entry = IssueActivity(
                action=IssueActivity.ACTION_STATUS_CHANGED, data=data, notes='Kept',
            )
            self.assertIsInstance(entry.describe(terms), str)
        IssueActivity.objects.create(
            issue=self.issue, actor=self.user, action=IssueActivity.ACTION_STATUS_CHANGED,
            data={'kind': 'status_changed', 'from': [], 'to': {}},
        )
        self.assertEqual(self.page().status_code, 200)

    def test_titles_and_terms_are_escaped(self):
        self.org.terminology = {**WORDS, 'rock': '<b>Goal</b>', 'rocks': 'Goals'}
        self.org.save()
        IssueActivity.objects.create(
            issue=self.issue, actor=self.user, action=IssueActivity.ACTION_ROCK_LINKED,
            data={'kind': 'rock_linked', 'title': '<script>alert(1)</script>'},
        )
        resp = self.page()
        self.assertNotContains(resp, '<script>alert(1)</script>')
        self.assertContains(resp, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(resp, '<b>Goal</b>')

    def test_someone_from_another_organisation_cannot_open_the_page(self):
        other_org = Organization.objects.create(name='Other Org')
        outsider = User.objects.create_user(username='wordingoutsider', password='pw')
        Membership.objects.create(user=outsider, organization=other_org)
        IssueActivity.objects.create(
            issue=self.issue, actor=self.user, action=IssueActivity.ACTION_ROCK_LINKED,
            data={'kind': 'rock_linked', 'title': 'Faster billing'},
        )
        self.client.force_login(outsider)
        self.assertEqual(self.page().status_code, 404)

    def test_showing_the_activity_adds_no_queries_per_entry(self):
        def add(count, label):
            for n in range(count):
                IssueActivity.objects.create(
                    issue=self.issue, actor=self.user, action=IssueActivity.ACTION_ROCK_LINKED,
                    data={'kind': 'rock_linked', 'title': f'{label} {n}'},
                )

        add(3, 'First')
        self.page()  # the first request fills per-process caches
        with CaptureQueriesContext(connection) as few:
            self.page()
        add(27, 'More')
        with CaptureQueriesContext(connection) as many:
            self.page()
        self.assertEqual(len(few), len(many))


class ActivityBackfillTest(TestCase):
    """The migration turns the sentences the app used to save into data."""

    def setUp(self):
        org = Organization.objects.create(name='Backfill Org')
        team = Team.objects.create(organization=org, name='Backfill Team')
        self.user = User.objects.create_user(username='backfilluser', password='pw')
        self.issue = Issue.objects.create(
            title='Old one', originating_team=team, created_by=self.user,
        )
        # Run against the live models, which is fine while they match the
        # migration. If IssueActivity changes shape later, retire these tests.
        self.migration = import_module('apps.issues.migrations.0004_issueactivity_data')

    def entry(self, action, notes):
        return IssueActivity.objects.create(
            issue=self.issue, actor=self.user, action=action, notes=notes,
        )

    def test_known_sentences_become_data_and_everything_else_is_left(self):
        linked = self.entry('rock_linked', 'Linked to Rock "Say "hello" more".')
        status = self.entry('status_changed', 'Status changed from open to in_ids.')
        metric = self.entry('created', 'Created from off-track Scorecard metric "Cash".')
        todo = self.entry('created', 'Created by escalating overdue To-Do "Call".')
        comment = self.entry('comment', 'Linked to Rock "not an app entry".')
        moved = self.entry('status_changed', 'Moved from Sales to Ops.')
        resolved = self.entry('resolved', 'Status changed from open to in_ids.')
        headline = self.entry('created', 'Escalated from Level 10 Meeting headline on 2026-01-05')
        dropped = self.entry('dropped', 'Issue dropped.')
        dropped_typed = self.entry('dropped', 'No longer needed.')

        self.migration.notes_to_data(django_apps, None)

        def fresh(obj):
            obj.refresh_from_db()
            return obj.data, obj.notes

        self.assertEqual(fresh(linked), ({'kind': 'rock_linked', 'title': 'Say "hello" more'}, ''))
        self.assertEqual(
            fresh(status), ({'kind': 'status_changed', 'from': 'open', 'to': 'in_ids'}, ''),
        )
        self.assertEqual(fresh(metric), ({'kind': 'from_metric', 'name': 'Cash'}, ''))
        self.assertEqual(fresh(todo), ({'kind': 'from_todo', 'title': 'Call'}, ''))
        self.assertEqual(fresh(comment), ({}, 'Linked to Rock "not an app entry".'))
        self.assertEqual(fresh(moved), ({}, 'Moved from Sales to Ops.'))
        self.assertEqual(fresh(resolved), ({}, 'Status changed from open to in_ids.'))
        self.assertEqual(fresh(headline), ({'kind': 'from_headline', 'date': '2026-01-05'}, ''))
        self.assertEqual(fresh(dropped), ({'kind': 'dropped'}, ''))
        self.assertEqual(fresh(dropped_typed), ({}, 'No longer needed.'))

    def test_going_back_restores_the_sentences_and_leaves_typed_text(self):
        sentences = [
            ('rock_linked', 'Linked to Rock "Billing".'),
            ('status_changed', 'Status changed from open to in_ids.'),
            ('created', 'Created from off-track Scorecard metric "Cash".'),
            ('created', 'Created by escalating overdue To-Do "Call".'),
            ('dropped', 'Issue dropped.'),
            ('comment', 'Chased the supplier.'),
        ]
        entries = [self.entry(action, notes) for action, notes in sentences]
        self.migration.notes_to_data(django_apps, None)
        self.migration.data_to_notes(django_apps, None)
        for entry, (_, notes) in zip(entries, sentences):
            entry.refresh_from_db()
            self.assertEqual(entry.notes, notes)
