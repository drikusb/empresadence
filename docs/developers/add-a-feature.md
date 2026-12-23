---
description: Build a small feature from model to documentation, with the Harbour Lights demo data. Covers the migration, form, views, addresses, templates, vocabulary, organisation scoping, error messages and tests.
---

# Add a feature, start to finish

This tutorial walks through every part of a new feature: model, migration, form, views, addresses, templates, tests and a docs page. You build it on your own computer and try it with the Harbour Lights demo data.

The feature is a **team notice**: one line of news that a team leaves for its members, shown until a date. Priyanka Nair, who leads the Operations team at Harbour Lights, posts "Fuel dock card payments may be slow this weekend. The office can take payment." Tom Reyes and Bo Lindqvist see it on the Operations notice list.

:::{note}
Team notices are not part of Empresadence, and nobody has proposed them. They are a worked example, small enough to show every step. To add a real feature, start with an issue or a discussion on GitHub.
:::

Your organisation may have renamed some words. This page uses the default names. See the [glossary](../reference/glossary.md).

## Before you start

- Install the app for development and load the demo data. See [Install for development](../hosting/install-for-development.md).
- Read [How the app fits together](how-the-app-fits-together.md). This tutorial uses the scoping helpers and the vocabulary it describes.
- Branch from `main` as `feature/<name>`, as `CONTRIBUTING.md` asks.

The commands below run in the development stack, from the top of the repository. The `web` container sees your files, so a change to the code reloads the server.

## 1. Create the app

1. Create the folder and the app inside it.

   ```bash
   mkdir apps/notices
   docker compose exec web python manage.py startapp notices apps/notices
   ```

   On a Linux host, files made inside the container belong to root. To make them yours, run the command as your own user with `docker compose exec --user "$(id -u):$(id -g)" web python manage.py startapp notices apps/notices`. This form is given as a pointer and has not been tested for this guide.

2. Open `apps/notices/apps.py` and set the full name of the package.

   ```python
   from django.apps import AppConfig


   class NoticesConfig(AppConfig):
       default_auto_field = 'django.db.models.BigAutoField'
       name = 'apps.notices'
       verbose_name = 'Notices'
   ```

3. Add the app to `INSTALLED_APPS` in `config/settings/base.py`, after `'apps.notifications'`.

   ```python
       'apps.notifications',
       'apps.notices',
   ```

4. Replace `apps/notices/tests.py` with a `tests` package: delete the file and create an empty `apps/notices/tests/__init__.py`. Most apps keep their tests this way.

## 2. Write the model

A record that belongs to a team has a foreign key to `Team`. Everything else about scoping follows from that key.

```python
# apps/notices/models.py
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.db import models

from apps.accounts.models import Team


def _default_expiry():
    return date.today() + timedelta(days=7)


class Notice(models.Model):
    """One line of news a team leaves for its members, shown until it expires."""

    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='notices')
    author = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name='notices',
    )
    text = models.CharField(max_length=280)
    expires_on = models.DateField(default=_default_expiry)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['expires_on', 'created_at']

    def __str__(self):
        return self.text

    @property
    def is_current(self):
        return self.expires_on >= date.today()
```

The default is a function at module level, not a `lambda`, because a migration must be able to import it.

The author is set to `None` if their account is deleted, so the notice stays. `Headline.author` in `apps/meetings/models.py` works the same way.

## 3. Make and run the migration

1. Make the migration.

   ```bash
   docker compose exec web python manage.py makemigrations notices
   ```

   You see `apps/notices/migrations/0001_initial.py` with `+ Create model Notice`.

2. Apply it.

   ```bash
   docker compose exec web python manage.py migrate
   ```

Commit the migration with the model. [Migrations for contributors](migrations.md) covers numbering, data migrations and what to say in your pull request.

## 4. Write the form

A form takes the active team as a `team=` argument from the view. A notice always goes to the active team, so `team` is not a field on the form. This is the rule in `CONTRIBUTING.md`.

```python
# apps/notices/forms.py
from datetime import date

from django import forms

from .models import Notice


class NoticeForm(forms.ModelForm):
    class Meta:
        model = Notice
        fields = ['text', 'expires_on']
        labels = {'text': 'Notice', 'expires_on': 'Show until'}
        widgets = {
            'text': forms.TextInput(attrs={'class': 'form-control'}),
            'expires_on': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
        }

    def __init__(self, *args, team=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.team = team

    def clean_expires_on(self):
        expires_on = self.cleaned_data['expires_on']
        if expires_on < date.today():
            raise forms.ValidationError(
                'That date has already passed, so nobody would see the notice. '
                'Choose today or a later date.'
            )
        return expires_on

    def clean(self):
        cleaned = super().clean()
        if self.team is None:
            raise forms.ValidationError(
                'You are not in a team yet, so there is nowhere to post this notice. '
                'Nothing has been saved. Ask an Admin to add you to a team, then try again.'
            )
        return cleaned
```

Where people choose which of their teams a record goes to, as they do for Priorities, Actions and Blockers, use `TeamPickerMixin` from `apps/accounts/scoping.py`. `ToDoForm` in `apps/todos/forms.py` shows how.

(error-messages)=
### Write error messages people can act on

Every message in the app follows the same pattern. The error pages in `templates/404.html` and `templates/500.html`, and the form messages in `apps/todos/forms.py`, are examples. A good message:

- says what happened, and why
- says what was not affected, when that matters, such as "Nothing has been saved"
- says how to put it right
- gives a way out, such as another date, another team or a person to ask
- uses no technical words, and does not blame the reader

"That date has already passed, so nobody would see the notice. Choose today or a later date." follows the pattern. "Invalid date" does not.

## 5. Write the views

Every view gets `LoginRequiredMixin`. Every query is limited to the active organisation, and lists are limited to the active team.

```python
# apps/notices/views.py
from datetime import date

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, ListView

from apps.accounts.scoping import OrgScopedMixin, get_active_team

from .forms import NoticeForm
from .models import Notice


class NoticeListView(LoginRequiredMixin, ListView):
    template_name = 'notices/notice_list.html'
    context_object_name = 'notices'

    def get_queryset(self):
        team = get_active_team(self.request)
        if team is None:
            return Notice.objects.none()
        return (
            Notice.objects
            .filter(team=team, expires_on__gte=date.today())
            .select_related('author')
        )


class NoticeCreateView(LoginRequiredMixin, CreateView):
    model = Notice
    form_class = NoticeForm
    template_name = 'notices/notice_form.html'
    success_url = reverse_lazy('notices:list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['team'] = get_active_team(self.request)
        return kwargs

    def form_valid(self, form):
        form.instance.team = form.team
        form.instance.author = self.request.user
        messages.success(self.request, f'Notice posted to {form.team.name}.')
        return super().form_valid(form)


class NoticeDeleteView(LoginRequiredMixin, OrgScopedMixin, DeleteView):
    model = Notice
    template_name = 'notices/notice_confirm_delete.html'
    success_url = reverse_lazy('notices:list')

    def form_valid(self, form):
        messages.success(self.request, 'Notice deleted.')
        return super().form_valid(form)
```

- The list filters on the active team. When Priyanka has Operations selected, she sees the Operations notices and none from Leadership.
- The create view saves the notice to the active team. The team comes from the session, never from the submitted form.
- The delete view reaches a notice by its primary key, so it uses `OrgScopedMixin`. `Notice` reaches its organisation through `team__organization`, the mixin's default, so no `org_lookup` is needed. A notice from another organisation gives a "not found" page.

In a plain `View` that loads one record, use `get_org_object_or_404(request, Notice, pk=pk)` in place of `get_object_or_404`.

## 6. Add the addresses

1. Create `apps/notices/urls.py`.

   ```python
   from django.urls import path

   from . import views

   app_name = 'notices'

   urlpatterns = [
       path('', views.NoticeListView.as_view(), name='list'),
       path('new/', views.NoticeCreateView.as_view(), name='create'),
       path('<int:pk>/delete/', views.NoticeDeleteView.as_view(), name='delete'),
   ]
   ```

2. Mount it in `config/urls.py`, after the `notifications/` line. Each feature app has its own prefix there. `apps.accounts` and `apps.audit` are mounted at the root, so their addresses, such as `/teams/` and `/org/audit/`, have no prefix.

   ```python
       path('notices/', include('apps.notices.urls', namespace='notices')),
   ```

## 7. Write the templates

Templates go in `templates/notices/` and extend `base.html`.

Use the organisation's words for anything in the vocabulary. Write `{{ terms.issue }}`, never the word "Blocker". Harbour Lights could rename Blockers to Obstacles tomorrow, and every page must follow. "Notice" is a new word that is not in the vocabulary, so it is typed out here.

```django
{# templates/notices/notice_list.html #}
{% extends "base.html" %}
{% block page_title %}Notices{% endblock %}

{% block content %}
<div class="d-flex align-items-center justify-content-between mb-3">
    <h1 class="h3 mb-0">Notices for {{ active_team.name }}</h1>
    <a href="{% url 'notices:create' %}" class="btn btn-primary">New notice</a>
</div>
<p class="text-muted">A notice is news for the team.</p>
<p class="text-muted">For a problem the team must solve, use <a href="{% url 'issues:create' %}">New {{ terms.issue }}</a>.</p>

{% for notice in notices %}
<div class="card border-0 shadow-sm mb-2">
    <div class="card-body d-flex justify-content-between align-items-start gap-3">
        <div>
            <p class="mb-1">{{ notice.text }}</p>
            <p class="small text-muted mb-0">
                {{ notice.author.get_full_name|default:notice.author.username|default:"A former member" }},
                shown until {{ notice.expires_on|date:"j F Y" }}
            </p>
        </div>
        <a href="{% url 'notices:delete' notice.pk %}" class="btn btn-sm btn-outline-danger">
            Delete<span class="visually-hidden"> this notice</span>
        </a>
    </div>
</div>
{% empty %}
<p>{{ active_team.name|default:"Your team" }} has no notices.</p>
{% endfor %}
{% endblock %}
```

`active_team` and `terms` come from the context processors. You do not add them in the view.

The form template shows the form's own errors above the fields, and each field's errors under it.

```django
{# templates/notices/notice_form.html #}
{% extends "base.html" %}
{% block page_title %}New notice{% endblock %}

{% block content %}
<h1 class="h3 mb-3">New notice</h1>
<form method="post" novalidate class="card border-0 shadow-sm card-body">
    {% csrf_token %}
    {% if form.non_field_errors %}
    <div class="alert alert-danger">
        {% for error in form.non_field_errors %}<div>{{ error }}</div>{% endfor %}
    </div>
    {% endif %}
    {% for field in form %}
    <div class="mb-3">
        <label for="{{ field.id_for_label }}" class="form-label fw-semibold">{{ field.label }}</label>
        {{ field }}
        {% for error in field.errors %}<div class="text-danger small mt-1">{{ error }}</div>{% endfor %}
    </div>
    {% endfor %}
    <div class="d-flex gap-2">
        <button type="submit" class="btn btn-primary">Post notice</button>
        <a href="{% url 'notices:list' %}" class="btn btn-outline-secondary">Cancel</a>
    </div>
</form>
{% endblock %}
```

The delete template, `templates/notices/notice_confirm_delete.html`, shows `{{ object.text }}` and a form that posts back to the same address, with **Delete** and **Cancel**.

In Python, get words with `get_terms(request)`, for example `get_terms(request).issue`. Outside a request, such as in an email, use `terms_for(org)`.

## 8. Include the new model in exports

An organisation's export holds every model from the apps in `PORTABLE_APPS`. Add the app label to that list in `apps/accounts/portability/export.py`, so Harbour Lights' notices leave with the rest of its data.

```python
PORTABLE_APPS = (
    'accountability', 'accounts', 'issues', 'meetings', 'notices', 'notifications', 'rocks',
    'scorecards', 'todos', 'vto',
)
```

`collect()` finds `Notice` through its `team` foreign key. The test `test_every_model_in_the_portable_apps_is_collected_or_excluded` in `apps/accounts/tests/test_portability.py` fails if a model in these apps is neither exported nor listed in `EXCLUDED_MODELS`.

## 9. Write the tests

1. Create `apps/notices/tests/test_views.py`. Build the Harbour Lights records the test needs.

   ```python
   from datetime import date, timedelta

   from django.contrib.auth.models import User
   from django.test import TestCase

   from apps.accounts.models import Membership, Organization, Team
   from apps.notices.models import Notice


   class NoticeViewsTest(TestCase):
       def setUp(self):
           self.org = Organization.objects.create(name='Harbour Lights', slug='harbour-lights')
           self.operations = Team.objects.create(organization=self.org, name='Operations')
           self.priyanka = User.objects.create_user(
               username='priyanka', first_name='Priyanka', last_name='Nair',
               password='harbour-lights-demo',
           )
           Membership.objects.create(
               user=self.priyanka, organization=self.org, role=Membership.ROLE_LEADER,
           )
           self.priyanka.profile.teams.add(self.operations)
           self.client.force_login(self.priyanka)

       def test_list_shows_current_notices_only(self):
           Notice.objects.create(
               team=self.operations, author=self.priyanka,
               text='Fuel dock card payments may be slow this weekend.',
           )
           Notice.objects.create(
               team=self.operations, author=self.priyanka,
               text='The crane is out of service until the inspector has visited.',
               expires_on=date.today() - timedelta(days=1),
           )
           response = self.client.get('/notices/')
           self.assertContains(response, 'Fuel dock card payments may be slow this weekend.')
           self.assertNotContains(response, 'The crane is out of service')

       def test_list_uses_the_organisations_word_for_a_blocker(self):
           self.org.terminology = {'issue': 'Obstacle', 'issues': 'Obstacles'}
           self.org.save()
           response = self.client.get('/notices/')
           self.assertContains(
               response,
               'For a problem the team must solve, use '
               '<a href="/issues/new/">New Obstacle</a>.',
           )
           self.assertNotContains(response, 'Blocker')

       def test_create_saves_to_the_active_team(self):
           response = self.client.post('/notices/new/', {
               'text': 'Fuel dock card payments may be slow this weekend.',
               'expires_on': (date.today() + timedelta(days=3)).isoformat(),
           })
           self.assertRedirects(response, '/notices/')
           notice = Notice.objects.get()
           self.assertEqual(notice.team, self.operations)
           self.assertEqual(notice.author, self.priyanka)

       def test_a_past_date_is_refused_with_a_way_forward(self):
           response = self.client.post('/notices/new/', {
               'text': 'Fuel dock card payments may be slow this weekend.',
               'expires_on': (date.today() - timedelta(days=1)).isoformat(),
           })
           self.assertContains(response, 'Choose today or a later date.')
           self.assertFalse(Notice.objects.exists())
   ```

   The terminology test looks for a sentence that only the notice page has. The navigation bar also has a **New Obstacle** link, so a check for those two words alone would pass even if the notice page typed the default word.

2. Add the delete address to the organisation isolation tests. [Testing](testing.md#isolation-tests) shows the two changes to `apps/accounts/tests/test_isolation.py`.

3. Run the tests for the new app, then the whole suite. Run the whole suite even if you only changed `test_isolation.py`: other tests, such as `test_tenancy.py`, use `build_org()` and `pk_urls()` too.

   ```bash
   docker compose exec web python manage.py test apps.notices
   docker compose exec web python manage.py test apps
   docker compose exec web python manage.py makemigrations --check --dry-run
   ```

   The last command prints `No changes detected` when every model change has a migration.

## 10. Try it with the demo data

1. Open `http://localhost:8000/accounts/login/` and sign in as `priyanka`. The password is `harbour-lights-demo`.

2. Switch the team in the navigation bar to Operations.

3. Go to `http://localhost:8000/notices/new/`. Type "Fuel dock card payments may be slow this weekend. The office can take payment." and select **Post notice**.

   You see the notice list for Operations, and a green message that says "Notice posted to Operations."

4. Sign out, and sign in as `tom`. Go to `/notices/`.

   You see Priyanka's notice. Tom is only in Operations, so it is his active team.

5. Sign in as `christopher` and go to `/notices/`.

   Christopher is only in Leadership, so he sees "Leadership has no notices."

## 11. Document it

A change that people can see needs a docs page in the same pull request.

1. Write a how-to guide in `docs/how-to/`, such as `post-a-team-notice.md`. Follow [Add a page](../contributing/add-a-page.md) and the [style guide](../contributing/style-guide.md).
2. Use Priyanka and the Operations team in its steps, as above.
3. If the guide needs a screenshot, add the records to `docs/_tools/seed_demo.py` and the picture to the screenshot script. See [Screenshots](../contributing/screenshots.md).
4. If you add a page to the app, add it to the accessibility check too. See [Testing](testing.md#accessibility-check).

## What happens next

Open a pull request with the model, migration, code, templates, tests and docs together. CI runs the tests, checks for missing migrations and builds the docs. Say in the description that the pull request adds a migration. See [What to say in your pull request](#migration-pull-request).
