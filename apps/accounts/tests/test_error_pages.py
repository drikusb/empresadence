import logging
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.utils.functional import SimpleLazyObject
from django.views.defaults import permission_denied
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.accounts import error_views
from apps.accounts.models import Membership, Organization, Team


def make_member(username='robin', role=Membership.ROLE_MEMBER, support_email=''):
    org = Organization.objects.create(name='Harbour Lights', support_email=support_email)
    team = Team.objects.create(organization=org, name='Leadership')
    user = User.objects.create_user(
        username=username, password='pw', email=f'{username}@example.com',
    )
    Membership.objects.create(user=user, organization=org, role=role)
    user.profile.teams.add(team)
    return org, team, user


class NotFoundPageTest(TestCase):
    def setUp(self):
        self.org, self.team, self.user = make_member(support_email='help@harbour.example')
        self.client.force_login(self.user)

    def test_says_what_happened_what_is_unaffected_and_where_to_go(self):
        response = self.client.get('/rocks/999999/')
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "We can't find that page", status_code=404)
        self.assertContains(response, 'Nothing has been changed', status_code=404)
        self.assertContains(response, 'Back to the dashboard', status_code=404)
        self.assertContains(response, 'help@harbour.example', status_code=404)


class ForbiddenPageTest(TestCase):
    def test_a_limited_action_explains_who_may_do_it_and_that_nothing_changed(self):
        org, team, user = make_member()
        request = RequestFactory().get('/')
        request.user = user
        request.session = self.client.session
        response = permission_denied(request, PermissionDenied())
        body = response.content.decode()
        self.assertEqual(response.status_code, 403)
        self.assertIn("Your account can't do that", body)
        self.assertIn('Nothing has been changed', body)
        self.assertIn("ask one of your organisation's admins", body)
        self.assertNotIn('access to this organisation', body)

    def test_the_closed_organisation_page_is_not_replaced_by_the_limited_action_one(self):
        org, team, user = make_member()
        request = RequestFactory().get('/')
        request.user = user
        request.session = self.client.session
        request.locked_out_of_org = True
        body = permission_denied(request, PermissionDenied()).content.decode()
        self.assertIn('have access to this organisation', body)
        self.assertNotIn("Your account can't do that", body)


class ServerErrorPageTest(TestCase):
    def setUp(self):
        self.org, self.team, self.user = make_member(support_email='help@harbour.example')

    def render(self, user=None):
        request = RequestFactory().get('/rocks/')
        request.user = user or self.user
        request.session = self.client.session
        with self.assertLogs('apps.accounts.error_views', level='ERROR') as logs:
            response = error_views.server_error(request)
        return response, logs.output[0]

    def test_the_page_carries_the_reference_that_is_in_the_log(self):
        response, line = self.render()
        body = response.content.decode()
        self.assertEqual(response.status_code, 500)
        reference = line.split('ref=')[1].split()[0]
        self.assertRegex(reference, r'^ERR-[A-Z2-9]{6}$')
        self.assertIn(reference, body)
        self.assertIn('a technical issue on our end', body)
        self.assertIn('It is not something you did', body)
        self.assertIn('Everything saved before this is unaffected', body)
        self.assertIn(f'path=/rocks/ user={self.user.pk}', line)

    def test_the_log_line_has_ids_only(self):
        _, line = self.render()
        self.assertNotIn(self.user.email, line)
        self.assertNotIn(self.user.username, line)

    def test_it_still_renders_with_no_user_and_no_organisation(self):
        request = RequestFactory().get('/')
        with self.assertLogs('apps.accounts.error_views', level='ERROR'):
            response = error_views.server_error(request)
        self.assertEqual(response.status_code, 500)
        self.assertIn("tell one of your organisation's admins", response.content.decode())

    def test_it_still_renders_when_loading_the_user_fails(self):
        # With the database down, reading the lazy user raises.
        def unreachable():
            raise RuntimeError('database is down')

        request = RequestFactory().get('/rocks/')
        request.user = SimpleLazyObject(unreachable)
        with self.assertLogs('apps.accounts.error_views', level='ERROR') as logs:
            response = error_views.server_error(request)
        self.assertEqual(response.status_code, 500)
        reference = logs.output[0].split('ref=')[1].split()[0]
        self.assertIn(reference, response.content.decode())
        self.assertIn('user=None', logs.output[0])

    def test_it_runs_no_queries(self):
        request = RequestFactory().get('/')
        request.host_org = self.org
        with self.assertNumQueries(0), self.assertLogs('apps.accounts.error_views', level='ERROR'):
            response = error_views.server_error(request)
        self.assertIn('help@harbour.example', response.content.decode())

    def test_a_broken_template_still_gives_a_page_with_the_reference(self):
        with mock.patch.object(error_views.loader, 'render_to_string', side_effect=RuntimeError):
            with self.assertLogs('apps.accounts.error_views', level='ERROR') as logs:
                response = error_views.server_error(RequestFactory().get('/'))
        self.assertEqual(response.status_code, 500)
        self.assertIn(logs.output[0].split('ref=')[1].split()[0], response.content.decode())

    def test_the_path_is_written_to_the_log_as_one_line(self):
        request = RequestFactory().get('/')
        request.path = '/x\nServer error ref=ERR-FAKE00 user=1'
        with self.assertLogs('apps.accounts.error_views', level='ERROR') as logs:
            error_views.server_error(request)
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn('\n', logs.output[0])

    def test_the_template_needs_nothing_from_the_rest_of_the_site(self):
        source = (Path(settings.BASE_DIR) / 'templates' / '500.html').read_text(encoding='utf-8')
        for tag in (
            '{% extends', '{% load', '{% static', '{% url', '{% include',
            '{{ brand', '{{ terms', '{{ user', '{{ request',
        ):
            self.assertNotIn(tag, source)

    @override_settings(DEBUG=False)
    def test_an_unhandled_exception_reaches_the_page(self):
        client = Client(raise_request_exception=False)
        client.force_login(self.user)
        with mock.patch('apps.accounts.views.HomeView.get', side_effect=RuntimeError('boom')):
            with self.assertLogs(level='ERROR'):
                response = client.get('/')
        self.assertEqual(response.status_code, 500)
        self.assertIn("We couldn't show that page", response.content.decode())
        self.assertNotIn('boom', response.content.decode())


class ExpiredFormPageTest(TestCase):
    def test_a_form_with_no_token_gets_an_explanation_and_a_way_back(self):
        org, team, user = make_member()
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)
        logging.disable(logging.WARNING)
        self.addCleanup(logging.disable, logging.NOTSET)
        response = client.post(reverse('logout'))
        body = response.content.decode()
        self.assertEqual(response.status_code, 403)
        self.assertIn('Your form was not sent', body)
        self.assertIn('Nothing was saved or changed', body)
        self.assertIn('reload the page and send the form again', body)
        self.assertNotIn('CSRF', body)


class ErrorAlertStyleTest(TestCase):
    def test_an_error_message_is_shown_as_a_red_alert(self):
        org, team, user = make_member()
        self.client.force_login(user)
        url = reverse('vision:section_edit', kwargs={'key': 'nope'})
        response = self.client.get(url, follow=True)
        self.assertContains(response, 'alert-danger')
        self.assertNotContains(response, 'alert-error')
        self.assertContains(response, 'That section could not be found, so nothing was changed')

    def test_the_admin_keeps_its_own_error_class(self):
        # The Django admin styles messages by the "error" class.
        self.assertIn('error', settings.MESSAGE_TAGS[40].split())
