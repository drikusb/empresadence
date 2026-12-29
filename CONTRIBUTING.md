# Contributing to Empresadence

Thanks for your interest in contributing! Empresadence is an open-source, self-hosted platform for running a leadership team's operating rhythm — weekly meetings, quarterly priorities, issue-solving, a vision document and a roles chart, with every module's vocabulary configurable per organisation. All contributions — bug fixes, new features, docs, and tests — are welcome.

---

## Table of Contents

- [Prerequisites](#prerequisites)
- [Getting started](#getting-started)
- [Running tests](#running-tests)
- [Code style](#code-style)
- [Branching and PRs](#branching-and-prs)
- [Commit messages](#commit-messages)
- [Project structure](#project-structure)

---

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) + Docker Compose v2
- Python 3.12+ (only needed if running outside Docker; Django 6.1 needs 3.12 or later)
- Git

---

## Getting started

```bash
# 1. Fork and clone
git clone https://github.com/YOUR_USERNAME/empresadence.git
cd empresadence

# 2. Copy the example env file
cp .env.example .env

# 3. Start the stack
docker compose up --build
```

The app will be available at **http://localhost:8000**.

On every start the entrypoint runs `migrate` and `collectstatic`. It also creates a site administrator from `DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_EMAIL` and `DJANGO_SUPERUSER_PASSWORD`, if that account does not exist yet. With the example settings, sign in as `admin` with the password `adminpass`. To create another one by hand:

```bash
docker compose exec web python manage.py createsuperuser
```

See [Install for development](docs/hosting/install-for-development.md) for the full steps, including the Harbour Lights demo data.

---

## Running tests

```bash
# All tests
docker compose exec web python manage.py test apps

# Single app
docker compose exec web python manage.py test apps.rocks

# With coverage
docker compose exec web coverage run manage.py test apps
docker compose exec web coverage report
```

CI fails if total test coverage is under 60%. New features should include tests. See [Testing](docs/developers/testing.md).

### Accessibility check

A separate check opens the main pages in a headless browser and runs the [axe-core](https://github.com/dequelabs/axe-core) rules for WCAG 2.2 levels A and AA over them, then presses Tab through the sign-in, Priority and Action forms to confirm the focus order. It is not part of `manage.py test apps`, because it needs a browser. It is driven from Python by [Playwright](https://playwright.dev/python/), so there is still no Node.js and no build step in the project.

```bash
# One-off set-up (inside the dev container, or any environment that can reach the database)
pip install -r requirements-dev.txt
playwright install --with-deps --only-shell chromium

python manage.py collectstatic --noinput
python manage.py test accessibility
```

Problems that are known and not yet fixed are listed in `accessibility/known_violations.toml`, one entry per rule and page, each with a reason. The check fails when it finds a violation that is not on that list, and also when a listed one has gone away, so fix the page and delete the entry in the same PR. Add an entry only when the fix does not belong in your PR, and say why in the reason.

CI runs this as the **Accessibility check** job and attaches the full report to the run summary. For now the job reports without blocking a merge.

### Dependency audit

The **Dependency audit** workflow runs [pip-audit](https://github.com/pypa/pip-audit) over `requirements-dev.txt`. That covers every pinned package, the packages each one installs, and the development tools. It runs on every PR, on every push to `main` and once a week, because a new advisory can affect a package nobody has changed. It fails when a package has a published advisory.

```bash
pip install -r requirements-dev.txt
pip-audit --requirement requirements-dev.txt --vulnerability-service osv
```

When an advisory has a fixed version, bump the pin. When it has none, or the affected code is never called, add `--ignore-vuln <ID>` to `.github/workflows/dependency-audit.yml` with a comment that says why, and delete it once a fix is out.

---

## Code style

- **Python**: follow PEP 8. No external linter is enforced yet, but keep lines under 100 characters.
- **Django**: class-based views, `LoginRequiredMixin` on everything, no raw SQL.
- **Templates**: Bootstrap 5 only — no additional CSS frameworks. Minimal vanilla JS; no frontend build step.
- **No comments** that explain *what* the code does — only *why* if the reason is non-obvious.
- **No print statements** — use Django's logging if you need debug output.
- **Migrations**: always commit migrations alongside model changes. CI will fail if migrations are missing.
- **Docs examples**: every example and screenshot in `docs/` uses the Harbour Lights demo data from `docs/_tools/seed_demo.py`. See the style guide in `docs/contributing/style-guide.md`.

---

## Branching and PRs

| Branch | Purpose |
|--------|---------|
| `main` | Stable, always deployable |
| `feature/<name>` | New features |
| `fix/<name>` | Bug fixes |
| `chore/<name>` | Maintenance, deps, docs |

1. Branch off `main`.
2. Keep PRs focused — one feature or fix per PR.
3. Make sure `docker compose exec web python manage.py test apps` passes locally before opening a PR.
4. Fill in the PR description: what changed and why, plus a short test plan.

CI runs automatically on every PR. A PR cannot be merged if tests fail or coverage drops below 60%.

---

## Commit messages

Use the imperative mood, present tense. Keep the subject line under 72 characters.

```
Add milestone due-date warning on Rock detail

Long description if needed — explain WHY, not what.
```

Common prefixes:

| Prefix | When to use |
|--------|-------------|
| `Add` | New feature or file |
| `Fix` | Bug fix |
| `Update` | Change to existing feature |
| `Remove` | Delete code or file |
| `Refactor` | Code change with no behaviour change |
| `Test` | Adding or updating tests |
| `Docs` | Documentation only |
| `Chore` | Dependencies, CI, tooling |

---

## Project structure

```
apps/
  accounts/       # Organisations, memberships, teams, user profiles
  audit/          # Audit log
  rocks/          # Quarterly priorities (Rocks), milestones
  issues/         # Blockers with PSR workflow and delegation
  todos/          # Weekly Actions (To-Dos)
  scorecards/     # Weekly metrics and 13-week history
  vision/         # Vision and Delivery Board (8 sections)
  accountability/ # Org Chart (org tree)
  meetings/       # Weekly Meeting runner
  notifications/  # Daily emails and email preferences

config/
  settings/
    base.py         # Shared settings
    development.py  # Local dev (DEBUG=True)
    production.py   # Production hardening

templates/        # All Django templates (per-app subdirectories)
static/           # CSS and JS
nginx/            # Nginx config for production
```

Each module lives in its own Django app. Views are class-based. Forms receive the active team as a `team=` argument from the view, so their choices are limited to it. Where a record always goes to the active team, `team` is not a form field. Where people choose which of their teams a record goes to, use `TeamPickerMixin` from `apps/accounts/scoping.py`.

Every record reachable by primary key must be limited to the active organisation. Use `OrgScopedMixin` on generic detail, update and delete views and `get_org_object_or_404()` in plain `View` classes (both in `apps/accounts/scoping.py`), and add the new URL to `apps/accounts/tests/test_isolation.py`.

---

## Questions?

Open a [GitHub Discussion](https://github.com/drikusb/empresadence/discussions) or file an issue. We're happy to help.
