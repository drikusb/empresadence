import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase

from apps.accounts.branding import NAVBAR_CLASSES
from apps.accounts.models import Membership, Organization

SEARCH_FORM = re.compile(r'<form[^>]*role="search".*?</form>', re.DOTALL)


class NavbarSearchTest(TestCase):
    """The search box takes its colours from the bar it sits in, whatever the navbar style."""

    def setUp(self):
        self.org = Organization.objects.create(name='Harbour Lights')
        self.user = User.objects.create_user(username='ada', password='pw')
        Membership.objects.create(user=self.user, organization=self.org, role=Membership.ROLE_ADMIN)
        self.client.force_login(self.user)

    def search_form(self, navbar_style):
        self.org.navbar_style = navbar_style
        self.org.primary_color = '#0f766e' if navbar_style == 'primary' else ''
        self.org.save()
        resp = self.client.get('/')
        self.assertContains(resp, f'navbar navbar-expand-lg {NAVBAR_CLASSES[navbar_style]}')
        return SEARCH_FORM.search(resp.content.decode()).group(0)

    def test_search_box_carries_no_fixed_colours_in_any_navbar_style(self):
        for navbar_style in NAVBAR_CLASSES:
            with self.subTest(navbar_style=navbar_style):
                form = self.search_form(navbar_style)
                self.assertIn('class="navbar-search ', form)
                self.assertIn('class="form-control"', form)
                self.assertIn('placeholder="Search… (/)"', form)
                for fixed in ['bg-dark', 'text-white', 'border-secondary', 'btn-outline-secondary', 'color:']:
                    self.assertNotIn(fixed, form)

    def test_stylesheet_styles_the_search_box_for_each_bar(self):
        css = (Path(settings.BASE_DIR) / 'static' / 'css' / 'app.css').read_text()
        for selector in [
            '.navbar-search {',
            '.navbar-dark .navbar-search {',
            '.navbar-dark.bg-dark .navbar-search {',
            '.navbar-search .form-control::placeholder {',
            '.navbar-search .form-control:focus,',
        ]:
            with self.subTest(selector=selector):
                self.assertIn(selector, css)
