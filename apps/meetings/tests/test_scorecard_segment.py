from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Membership, Organization, Team
from apps.meetings.models import Meeting
from apps.meetings.segments import METRICS_REVIEW
from apps.scorecards.models import Scorecard, ScorecardMetric


class ScorecardSegmentGoalFormatTest(TestCase):
    """The metrics review segment shows each goal the way the scorecard page does."""

    def setUp(self):
        org = Organization.objects.create(name='Harbour Lights')
        team = Team.objects.create(organization=org, name='Operations')
        self.user = User.objects.create_user(username='ada', password='pw')
        Membership.objects.create(user=self.user, organization=org, role=Membership.ROLE_ADMIN)
        self.user.profile.teams.add(team)
        scorecard = Scorecard.objects.create(name='Harbour numbers', team=team)
        for name, metric_type, goal, direction in [
            ('Visitor nights', ScorecardMetric.TYPE_INTEGER, '60', ScorecardMetric.DIR_ABOVE),
            ('Fuel dock takings', ScorecardMetric.TYPE_FLOAT, '12500', ScorecardMetric.DIR_ABOVE),
            ('Berths empty', ScorecardMetric.TYPE_PERCENTAGE, '7.5', ScorecardMetric.DIR_BELOW),
        ]:
            ScorecardMetric.objects.create(
                scorecard=scorecard, name=name, owner=self.user, metric_type=metric_type,
                goal_value=Decimal(goal), goal_direction=direction,
                frequency=ScorecardMetric.FREQ_WEEKLY,
            )
        self.meeting = Meeting.objects.create(team=team, scheduled_date=date.today())
        self.meeting.start()
        types = [entry['segment_type'] for entry in self.meeting.agenda]
        self.meeting.current_segment = types.index(METRICS_REVIEW)
        self.meeting.save(update_fields=['current_segment'])
        self.client.force_login(self.user)
        self.client.post(reverse('accounts:team_switch', args=[team.pk]), {'next': '/'})

    def test_goals_are_formatted_by_metric_type(self):
        resp = self.client.get(self.meeting.get_absolute_url())
        self.assertEqual(resp.status_code, 200)
        for goal in ['(≥ 60)', '(≥ 12,500.00)', '(≤ 7.5%)']:
            with self.subTest(goal=goal):
                self.assertContains(resp, goal)

    def test_raw_decimals_and_the_long_direction_label_are_gone(self):
        resp = self.client.get(self.meeting.get_absolute_url())
        for raw in ['60.0000', '12500.0000', '7.5000', 'higher is better', 'lower is better']:
            with self.subTest(raw=raw):
                self.assertNotContains(resp, raw)
