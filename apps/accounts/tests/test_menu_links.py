import json

from django.contrib.auth.models import User
from django.core.checks import run_checks
from django.test import SimpleTestCase, TestCase, override_settings

from apps.accounts.menu_links import get_user_menu_links, load_menu_links

from .test_memberships import TwoOrgMixin

EVERYONE = {'label': 'Team directory', 'url': 'accounts:team_list', 'icon': 'bi-people'}
ADMINS = {'label': 'Usage report', 'url': '/reports/usage/', 'admin_only': True}


def menu_warnings():
    return [message for message in run_checks() if message.id == 'accounts.W001']


class LoadMenuLinksTest(SimpleTestCase):
    def test_unset_means_no_links_and_no_warning(self):
        self.assertEqual(load_menu_links(), ([], []))
        self.assertEqual(menu_warnings(), [])

    @override_settings(EXTRA_USER_MENU_LINKS=json.dumps([EVERYONE, ADMINS]))
    def test_json_text_is_read_and_url_names_are_reversed(self):
        links, problems = load_menu_links()
        self.assertEqual(problems, [])
        self.assertEqual(links, [
            {'label': 'Team directory', 'url': '/teams/', 'icon': 'bi-people',
             'admin_only': False},
            {'label': 'Usage report', 'url': '/reports/usage/', 'icon': '', 'admin_only': True},
        ])
        self.assertEqual(menu_warnings(), [])

    @override_settings(EXTRA_USER_MENU_LINKS=[EVERYONE])
    def test_a_python_list_is_accepted(self):
        self.assertEqual(len(load_menu_links()[0]), 1)

    @override_settings(EXTRA_USER_MENU_LINKS=[EVERYONE, ADMINS])
    def test_admin_only_links_are_kept_from_members(self):
        self.assertEqual([link['label'] for link in get_user_menu_links(False)],
                         ['Team directory'])
        self.assertEqual([link['label'] for link in get_user_menu_links(True)],
                         ['Team directory', 'Usage report'])

    @override_settings(EXTRA_USER_MENU_LINKS='[{"label": "Broken"')
    def test_invalid_json_gives_no_links_and_a_warning(self):
        self.assertEqual(load_menu_links()[0], [])
        warnings = menu_warnings()
        self.assertEqual(len(warnings), 1)
        self.assertIn('not valid JSON', warnings[0].msg)

    @override_settings(EXTRA_USER_MENU_LINKS='{"label": "Not a list", "url": "/x/"}')
    def test_a_value_that_is_not_a_list_gives_a_warning(self):
        self.assertEqual(load_menu_links()[0], [])
        self.assertIn('must be a list', menu_warnings()[0].msg)

    def test_unusable_entries_are_left_out_and_reported(self):
        bad_entries = [
            'just text',
            {'url': '/no-label/'},
            {'label': 'No URL'},
            {'label': 'No such name', 'url': 'nowhere:missing'},
            {'label': 'Needs arguments', 'url': 'accounts:team_detail'},
            {'label': 'Another site', 'url': 'https://example.com/'},
            {'label': 'Scheme', 'url': 'javascript:alert(1)'},
            {'label': 'Protocol relative', 'url': '//example.com/'},
            {'label': 'Backslash', 'url': '/\\example.com/'},
            {'label': 'Tab', 'url': '/\t/example.com/'},
            {'label': 'Newline', 'url': '/\n/example.com/'},
            {'label': 'Space', 'url': '/a b/'},
            {'label': 'Icon newline', 'url': '/x/', 'icon': 'bi-x\n'},
            {'label': 'Mixed keys', 'url': '/x/', 1: 'one'},
            {'label': 'Bad icon', 'url': '/x/', 'icon': 'bi-x" onclick="y'},
            {'label': 'Text flag', 'url': '/x/', 'admin_only': 'false'},
            {'label': 'Misspelt flag', 'url': '/x/', 'admin-only': True},
        ]
        with override_settings(EXTRA_USER_MENU_LINKS=[EVERYONE] + bad_entries):
            links, problems = load_menu_links()
            warnings = menu_warnings()
        self.assertEqual([link['label'] for link in links], ['Team directory'])
        self.assertEqual(len(problems), len(bad_entries))
        self.assertEqual(len(warnings), len(bad_entries))
        self.assertIn('entry 2 ', warnings[0].msg)


class UserMenuLinksTest(TwoOrgMixin, TestCase):
    """The shared user is an admin of Alpha and a plain member of Beta."""

    def menu_labels(self):
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        return [link['label'] for link in resp.context['extra_user_menu_links']]

    def test_menu_is_unchanged_when_the_setting_is_unset(self):
        self.assertEqual(self.menu_labels(), [])

    @override_settings(EXTRA_USER_MENU_LINKS=[EVERYONE, ADMINS])
    def test_admin_only_link_follows_the_active_organisation(self):
        resp = self.client.get('/')
        self.assertEqual(resp.context['active_org'], self.alpha['org'])
        self.assertContains(
            resp,
            '<a class="dropdown-item" href="/teams/"><i class="bi bi-people me-1"></i>'
            'Team directory</a>',
            html=True,
        )
        self.assertContains(resp, 'href="/reports/usage/"')

        self.switch_to(self.beta)
        resp = self.client.get('/')
        self.assertContains(resp, 'Team directory')
        self.assertNotContains(resp, 'Usage report')
        self.assertNotContains(resp, '/reports/usage/')

    @override_settings(EXTRA_USER_MENU_LINKS=[ADMINS])
    def test_superuser_sees_admin_only_links(self):
        self.client.force_login(User.objects.create_superuser(username='root', password='pw'))
        self.assertEqual(self.menu_labels(), ['Usage report'])

    @override_settings(EXTRA_USER_MENU_LINKS=[
        {'label': '<b>Tom & Co</b>', 'url': '/a/?x=1&y="2"'},
    ])
    def test_label_and_url_are_escaped(self):
        resp = self.client.get('/')
        self.assertContains(resp, '&lt;b&gt;Tom &amp; Co&lt;/b&gt;')
        self.assertContains(resp, 'href="/a/?x=1&amp;y=&quot;2&quot;"')
        self.assertNotContains(resp, '<b>Tom')

    @override_settings(EXTRA_USER_MENU_LINKS='not json at all')
    def test_a_broken_setting_does_not_break_the_page(self):
        self.assertEqual(self.menu_labels(), [])

    @override_settings(EXTRA_USER_MENU_LINKS=[EVERYONE])
    def test_signed_out_pages_render(self):
        self.client.logout()
        resp = self.client.get('/accounts/login/')
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, 'Team directory')
