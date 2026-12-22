from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.test import TestCase

from apps.accounts.models import Membership, Organization, Team, UserProfile
from apps.accounts.scoping import is_team_leader
from apps.audit.models import AuditEvent


class TeamLeaderCanManageOwnTeamTest(TestCase):
    """A Leader may change membership of a team they are on, but no other (#137)."""

    def setUp(self):
        self.org = Organization.objects.create(name='Harbour')
        self.team = Team.objects.create(organization=self.org, name='Leadership')
        self.other_team = Team.objects.create(organization=self.org, name='Operations')
        self.leader = User.objects.create_user(username='leader', password='pw')
        self.member = User.objects.create_user(username='member', password='pw')
        Membership.objects.create(user=self.leader, organization=self.org, role=Membership.ROLE_LEADER)
        Membership.objects.create(user=self.member, organization=self.org, role=Membership.ROLE_MEMBER)
        UserProfile.objects.get_or_create(user=self.leader)
        UserProfile.objects.get_or_create(user=self.member)
        self.leader.profile.teams.add(self.team)

    def test_is_team_leader_true_only_on_own_team(self):
        self.assertTrue(is_team_leader(self.leader, self.team))
        self.assertFalse(is_team_leader(self.leader, self.other_team))

    def test_member_is_never_a_team_leader(self):
        self.assertFalse(is_team_leader(self.member, self.team))

    def test_leader_can_update_members_of_own_team(self):
        self.client.force_login(self.leader)
        resp = self.client.post(
            f'/teams/{self.team.pk}/members/', {'users': [self.leader.pk, self.member.pk]}
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn(self.team, self.member.profile.teams.all())

    def test_leader_cannot_update_members_of_a_different_team(self):
        self.client.force_login(self.leader)
        resp = self.client.post(f'/teams/{self.other_team.pk}/members/', {'users': [self.leader.pk]})
        self.assertEqual(resp.status_code, 403)

    def test_plain_member_cannot_update_team_members(self):
        self.client.force_login(self.member)
        resp = self.client.post(f'/teams/{self.team.pk}/members/', {'users': [self.member.pk]})
        self.assertEqual(resp.status_code, 403)

    def test_leader_sees_the_manage_members_control_on_own_team_page(self):
        self.client.force_login(self.leader)
        resp = self.client.get(f'/teams/{self.team.pk}/')
        self.assertTrue(resp.context['can_manage_members'])
        self.assertContains(resp, 'Save members')

    def test_leader_does_not_see_the_manage_members_control_on_another_team_page(self):
        self.client.force_login(self.leader)
        resp = self.client.get(f'/teams/{self.other_team.pk}/')
        self.assertFalse(resp.context['can_manage_members'])

    def test_get_is_not_allowed(self):
        self.client.force_login(self.leader)
        resp = self.client.get(f'/teams/{self.team.pk}/members/')
        self.assertEqual(resp.status_code, 405)

    def test_adding_and_removing_members_is_recorded_in_the_audit_log(self):
        self.client.force_login(self.leader)
        self.client.post(
            f'/teams/{self.team.pk}/members/', {'users': [self.leader.pk, self.member.pk]}
        )
        event = AuditEvent.objects.get(action='team.members_changed')
        self.assertEqual(event.actor, self.leader)
        self.assertEqual(event.details['added'], ['member'])
        self.assertEqual(event.details['removed'], [])

        self.client.post(f'/teams/{self.team.pk}/members/', {'users': [self.leader.pk]})
        event = AuditEvent.objects.filter(action='team.members_changed').latest('created_at')
        self.assertEqual(event.details['added'], [])
        self.assertEqual(event.details['removed'], ['member'])

    def test_resubmitting_the_same_members_writes_no_audit_event(self):
        self.client.force_login(self.leader)
        self.client.post(f'/teams/{self.team.pk}/members/', {'users': [self.leader.pk]})
        self.assertFalse(AuditEvent.objects.filter(action='team.members_changed').exists())


class TeamLeaderCannotRemoveAnAdminTest(TestCase):
    """A Leader may remove a Member or another Leader from their team, but not an
    Admin — an outgoing Leader can be removed by a peer, but demoting an Admin's
    team access stays an Admin-only action."""

    def setUp(self):
        self.org = Organization.objects.create(name='Harbour')
        self.team = Team.objects.create(organization=self.org, name='Leadership')
        self.leader = User.objects.create_user(username='leader', password='pw')
        self.other_leader = User.objects.create_user(username='otherleader', password='pw')
        self.admin = User.objects.create_user(username='admin', password='pw')
        Membership.objects.create(user=self.leader, organization=self.org, role=Membership.ROLE_LEADER)
        Membership.objects.create(
            user=self.other_leader, organization=self.org, role=Membership.ROLE_LEADER
        )
        Membership.objects.create(user=self.admin, organization=self.org, role=Membership.ROLE_ADMIN)
        for user in (self.leader, self.other_leader, self.admin):
            UserProfile.objects.get_or_create(user=user)
            user.profile.teams.add(self.team)

    def test_leader_can_remove_another_leader(self):
        self.client.force_login(self.leader)
        resp = self.client.post(f'/teams/{self.team.pk}/members/', {'users': [self.leader.pk, self.admin.pk]})
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn(self.team, self.other_leader.profile.teams.all())

    def test_leader_cannot_remove_an_admin(self):
        self.client.force_login(self.leader)
        resp = self.client.post(f'/teams/{self.team.pk}/members/', {'users': [self.leader.pk]})
        self.assertEqual(resp.status_code, 302)
        self.assertIn(self.team, self.admin.profile.teams.all())
        texts = [str(m) for m in get_messages(resp.wsgi_request)]
        self.assertTrue(any('only an Admin can remove an Admin' in text for text in texts))

    def test_admin_can_remove_an_admin(self):
        other_admin = User.objects.create_user(username='otheradmin', password='pw')
        Membership.objects.create(user=other_admin, organization=self.org, role=Membership.ROLE_ADMIN)
        UserProfile.objects.get_or_create(user=other_admin)
        other_admin.profile.teams.add(self.team)
        self.client.force_login(other_admin)

        resp = self.client.post(
            f'/teams/{self.team.pk}/members/',
            {'users': [self.leader.pk, self.other_leader.pk, other_admin.pk]},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn(self.team, self.admin.profile.teams.all())

    def test_removing_an_admin_is_not_recorded_as_removed(self):
        self.client.force_login(self.leader)
        self.client.post(
            f'/teams/{self.team.pk}/members/', {'users': [self.leader.pk, self.other_leader.pk]}
        )
        self.assertFalse(AuditEvent.objects.filter(action='team.members_changed').exists())
