import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase

from apps.accounts.models import Membership, Organization, Team

LONG_NAME = 'Harbour Lights Marina and Boatyard Cooperative'


class NavbarOverflowTest(TestCase):
    """Long names in the top bar are cut short whole, not wrapped or pushed off the edge."""

    def setUp(self):
        org = Organization.objects.create(
            name=LONG_NAME,
            terminology={'rock': 'Quarterly Objective', 'rocks': 'Quarterly Objectives'},
        )
        team = Team.objects.create(organization=org, name='Moorings and Visitor Berths')
        self.user = User.objects.create_user(
            username='ada', password='pw', first_name='Ada', last_name='Marsh',
        )
        Membership.objects.create(user=self.user, organization=org, role=Membership.ROLE_ADMIN)
        self.user.profile.teams.add(team)
        self.client.force_login(self.user)

    def test_brand_name_can_truncate(self):
        resp = self.client.get('/')
        self.assertContains(
            resp, f'<span class="text-truncate" title="{LONG_NAME}">{LONG_NAME}</span>', html=True,
        )

    def test_team_and_user_names_can_truncate(self):
        resp = self.client.get('/')
        self.assertContains(
            resp,
            '<span class="navbar-label d-none d-md-inline-block text-truncate">'
            'Moorings and Visitor Berths</span>',
            html=True,
        )
        self.assertContains(
            resp,
            '<span class="navbar-label d-inline-block text-truncate align-bottom">Ada Marsh</span>',
            html=True,
        )

    def test_stylesheet_keeps_items_whole_and_lets_them_wrap(self):
        css = (Path(settings.BASE_DIR) / 'static' / 'css' / 'app.css').read_text()
        css = re.sub(r'\s+', ' ', css)
        for rule in [
            '.navbar-expand-lg .nav-link { white-space: nowrap;',
            '.navbar-expand-lg .navbar-nav { flex-wrap: wrap;',
            '.navbar .navbar-label { max-width: 14rem;',
        ]:
            with self.subTest(rule=rule):
                self.assertIn(rule, css)

    def test_renamed_menu_item_is_rendered_whole(self):
        resp = self.client.get('/')
        self.assertContains(resp, 'Quarterly Objectives')
