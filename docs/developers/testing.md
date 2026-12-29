---
description: How the Empresadence tests are organised and how to run them. The organisation isolation tests, the accessibility check, the coverage threshold and the missing-migration check, with Harbour Lights examples.
---

# Testing

The tests use Django's test runner against PostgreSQL. The runner creates an empty test database, and every test starts with no records of its own, so each test builds the records it needs.

Your organisation may have renamed some words. This page uses the default names. See the [glossary](../reference/glossary.md).

## Where the tests are

| Path | What it holds |
|---|---|
| `apps/<app>/tests/` | The tests for each app, one file for each area, such as `test_models.py`, `test_views.py` and `test_terminology.py` |
| `apps/audit/tests.py` | The audit log tests, in one file |
| `apps/accounts/tests/test_isolation.py` | The organisation isolation tests. See [The organisation isolation tests](#isolation-tests) |
| `apps/accounts/tests/test_tenancy.py` | The same addresses again, on two organisations with their own hostnames |
| `apps/accounts/tests/test_trademark_sweep.py` | Fails if one of the removed trademarked words it lists appears in a template, or in a label, help text or choice in `apps/` |
| `accessibility/` | The accessibility check. It is not part of `manage.py test apps`. See [The accessibility check](#accessibility-check) |

Most apps have a `test_terminology.py`. Each one renames a word for an organisation and checks that the app's pages use the new word.

## Run the tests

Run these from the top of the repository, with the development stack started. They are the same commands as in `CONTRIBUTING.md` and `AGENTS.md`.

| To run | Command |
|---|---|
| Every test | `docker compose exec web python manage.py test apps` |
| One app | `docker compose exec web python manage.py test apps.rocks` |
| One file | `docker compose exec web python manage.py test apps.accounts.tests.test_isolation` |
| With coverage | `docker compose exec web coverage run manage.py test apps`, then `docker compose exec web coverage report` |
| The missing-migration check | `docker compose exec web python manage.py makemigrations --check --dry-run` |

The missing-migration check prints `No changes detected` when every model change has a migration. If it lists a migration, run `makemigrations` and commit the result. See [Migrations for contributors](migrations.md).

## Write a test with the demo data

New tests build only the Harbour Lights records they need, with the same names as `docs/_tools/seed_demo.py`. A reader can then match a test to the demo data they see in the browser. Existing tests were written before this rule and use other made-up names. Leave them as they are unless you are changing them anyway.

```python
from django.contrib.auth.models import User
from django.test import TestCase

from apps.accounts.models import Membership, Organization, Team
from apps.issues.models import Issue


class CraneBlockerTest(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Harbour Lights', slug='harbour-lights')
        self.operations = Team.objects.create(organization=self.org, name='Operations')
        self.tom = User.objects.create_user(
            username='tom', first_name='Tom', last_name='Reyes', password='harbour-lights-demo',
        )
        Membership.objects.create(user=self.tom, organization=self.org)
        self.tom.profile.teams.add(self.operations)
        self.client.force_login(self.tom)

    def test_blocker_page_shows_its_title(self):
        crane = Issue.objects.create(
            title='Crane is out of service until the inspector visits',
            originating_team=self.operations, created_by=self.tom,
        )
        response = self.client.get(f'/issues/{crane.pk}/')
        self.assertContains(response, 'Crane is out of service until the inspector visits')
```

The people in the demo data:

| Username | Name | Role | Teams |
|---|---|---|---|
| `ada` | Ada Marsh | Admin | Leadership, Operations |
| `priyanka` | Priyanka Nair | Team Leader | Operations, Leadership |
| `tom` | Tom Reyes | Team Member | Operations |
| `bo` | Bo Lindqvist | Team Member | Operations |
| `christopher` | Christopher Okafor | Team Member | Leadership |

The password for all five is `harbour-lights-demo`. Use `Membership.ROLE_ADMIN`, `Membership.ROLE_LEADER` and `Membership.ROLE_MEMBER` for the roles.

(isolation-tests)=
## The organisation isolation tests

`apps/accounts/tests/test_isolation.py` checks that a person in one organisation cannot reach another organisation's records by primary key.

It has two helpers:

- `build_org(label)` creates an organisation, a team, an Admin and one record of every kind. It returns them in a dictionary.
- `pk_urls(f)` returns every address that reaches one of those records by primary key. `gets` is a list of addresses. `posts` is a list of addresses, each with the form data it expects.

`OrganisationIsolationTest` builds two organisations and signs in to the first. It then checks that:

- every address of the other organisation's records gives 404, for GET and for POST
- every address of the person's own records gives 200 or 302

`TwoHostsIsolationTest` in `test_tenancy.py` runs the GET addresses again, with each organisation on its own hostname.

### Add a new address

When you add a page that reaches a record by primary key, add it here in the same pull request. This is the rule in `CONTRIBUTING.md`. For the team notice in [Add a feature, start to finish](add-a-feature.md):

1. In `build_org`, create one record and return it.

   ```python
   from apps.notices.models import Notice

   # inside build_org(), after the other records
   notice = Notice.objects.create(team=team, author=user, text=f'{label} notice')

   return {
       # the existing keys, then:
       'notice': notice,
   }
   ```

2. In `pk_urls`, add the address to `gets`, and to `posts` with the data the form expects. The delete page answers both: GET shows the confirmation and POST deletes.

   ```python
   gets = [
       # the existing addresses, then:
       f'/notices/{f["notice"].pk}/delete/',
   ]
   posts = [
       # the existing addresses, then:
       (f'/notices/{f["notice"].pk}/delete/', {}),
   ]
   ```

3. Run the whole suite. `build_org()` and `pk_urls()` are used by other tests too, such as `test_tenancy.py`, so a change here can affect them.

   ```bash
   docker compose exec web python manage.py test apps
   ```

(accessibility-check)=
## The accessibility check

The accessibility check opens the main pages in a headless Chromium and runs the axe-core rules for WCAG 2.2 levels A and AA. It also presses Tab through the sign-in, Priority and Action forms to check the focus order. It needs a browser, so it is not part of `manage.py test apps`.

Set it up once, inside the development container or any environment that can reach the database:

```bash
pip install -r requirements-dev.txt
playwright install --with-deps --only-shell chromium
```

Then run it:

```bash
python manage.py collectstatic --noinput
python manage.py test accessibility
```

To check only some pages while you fix them, list their names in `A11Y_PAGES`:

```bash
A11Y_PAGES=actions-list,action-form python manage.py test accessibility
```

The check creates its own small organisation in `accessibility/seed.py` and signs in as the Admin there. Its people and records differ from the `seed_demo.py` cast: the Admin there is `morgan`, not `ada`.

### Add a page to the check

1. If the page needs a record, create it in `seed()` in `accessibility/seed.py`, and add its primary key to the dictionary that `seed()` returns.

2. Add a line to `signed_in_pages()` in `accessibility/test_pages.py`, with a name and the address. For the team notice list:

   ```python
   ('notices-list', '/notices/'),
   ```

   For a page signed-out visitors see, add it to `SIGNED_OUT_PAGES`.

3. Run the check for that page only.

   ```bash
   A11Y_PAGES=notices-list python manage.py test accessibility
   ```

### Known problems

`accessibility/known_violations.toml` lists the problems that are known and not yet fixed. Each entry has a rule, a page and a reason. The check fails on a problem that is not listed, and on a listed one that has gone away. When you fix one, delete its entry in the same pull request.

## What CI runs

The **CI** workflow, in `.github/workflows/ci.yml`, runs on every pull request to `main`:

| Job | What it runs | Can fail the run |
|---|---|---|
| **Test** | `coverage run manage.py test apps --verbosity=2`, then `coverage report --fail-under=60` | Yes |
| **System check** | `python manage.py check --deploy`, then `python manage.py makemigrations --check --dry-run` | Yes, for a missing migration. The deploy check only reports |
| **Accessibility check** | `python manage.py test accessibility`, with the report attached to the run summary | No, for now. The job is set to `continue-on-error` |
| **Prod stack smoke-test** | Builds `docker-compose.prod.yml` and checks that the sign-in page answers | Yes |

`coverage report --fail-under=60` fails the job if total coverage is under 60%. The repository has no coverage configuration file, so the total counts every project file the test run imports. Add tests with every new feature.

The **Dependency audit** workflow, in `.github/workflows/dependency-audit.yml`, runs `pip-audit` over `requirements-dev.txt` on every pull request to `main`, on every push to `main` and every Monday. It fails when a pinned package, or a package one of them installs, has a published security advisory. Each advisory the workflow ignores has a comment that says why. To run it yourself:

```bash
pip install -r requirements-dev.txt
pip-audit --requirement requirements-dev.txt --vulnerability-service osv
```

The **Docs** workflow, in `.github/workflows/docs.yml`, builds the docs with warnings as errors, checks the images and runs Vale. See [Add a page](../contributing/add-a-page.md#check-your-work).
