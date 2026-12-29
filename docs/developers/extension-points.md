---
description: The places where a deployment can add to Empresadence without changing its code. Extra Django apps, extra menu links, names and branding, and the parts each organisation can change for itself.
---

# Extension points

These are the ways to add to Empresadence or change how it looks without changing its code. Anything not on this page needs a change to the code. In that case, open an issue or a pull request, so the change can help everyone.

[Configuration variables](../reference/configuration.md) lists every environment variable, with its default. This page covers the ones meant for extending the app, and how they work.

Your organisation may have renamed some words. This page uses the default names. See the [glossary](../reference/glossary.md).

## For a deployment

| Variable | Read in | What it does |
|---|---|---|
| `EXTRA_INSTALLED_APPS` | `config/settings/base.py` | Adds Django apps to the end of `INSTALLED_APPS` |
| `EXTRA_USER_MENU_LINKS` | `config/settings/base.py`, used by `apps/accounts/menu_links.py` | Adds links to the signed-in user's menu |
| `BRAND_NAME` | `config/settings/base.py`, as `DEFAULT_BRAND_NAME` | The name shown when no organisation's own name applies |
| `FOOTER_CREDIT` | `config/settings/base.py` | The credit line in the page footer. Set it to nothing to leave the line out |
| `OTP_TOTP_ISSUER` | `config/settings/base.py` | The name shown in authenticator apps for two-step sign-in |

(extra-installed-apps)=
### `EXTRA_INSTALLED_APPS`

A list of Django apps, separated by commas. Each one is added to the end of `INSTALLED_APPS`. The apps must be installed in the image the server runs.

```bash
EXTRA_INSTALLED_APPS=django.contrib.sites
```

An extra app can have its own models, migrations, views, templates and addresses, like any Django app. Two things to know:

- `config/urls.py` does not include an extra app's addresses. To serve its pages, the deployment needs its own URL configuration that includes `config.urls` and the app's URLs, set with `ROOT_URLCONF` in its own settings module.
- Templates in the project's `templates/` folder come first, because `TEMPLATES` lists that folder in `DIRS`. An extra app's templates are found after it.

`apps/accounts/tests/test_extra_apps.py` tests this variable.

(extra-user-menu-links)=
### `EXTRA_USER_MENU_LINKS`

A JSON list of links to add to the signed-in user's menu, the one under their name. They appear after **Users**. Use it to reach the pages of an extra app without changing `templates/base.html`.

Each entry is an object with these keys:

| Key | Required | What it is |
|---|---|---|
| `label` | Yes | The text in the menu |
| `url` | Yes | A URL name that reverses with no arguments, such as `accounts:team_list`, or a path on this site that starts with `/` |
| `icon` | No | A Bootstrap Icons class, such as `bi-water` |
| `admin_only` | No | `true` to show the link to Admins of the active organisation only |

For example, if Harbour Lights ran an extra app with a tide table page at `/tides/`, and an Admin-only report. In `.env`:

```ini
EXTRA_USER_MENU_LINKS=[{"label": "Tide tables", "url": "/tides/", "icon": "bi-water"}, {"label": "Berth report", "url": "/tides/berth-report/", "admin_only": true}]
```

Ada Marsh, an Admin, sees both links. Tom Reyes, a Team Member, sees **Tide tables** only.

`admin_only` decides who sees the link. It does not protect the page the link goes to. That page decides for itself who may open it.

An entry that cannot be used is left out of the menu. `python manage.py check` reports why, as warning `accounts.W001`. For example, an entry with an unknown key, or a URL name that does not reverse. A settings module can also set `EXTRA_USER_MENU_LINKS` to a Python list in place of JSON text.

`apps/accounts/tests/test_menu_links.py` tests this variable.

### Names and footer

`BRAND_NAME` and `FOOTER_CREDIT` set the defaults that `default_brand()` in `apps/accounts/branding.py` uses. An organisation's own name, logo and colours replace the default name on its pages. See [Where branding comes from](how-the-app-fits-together.md#where-branding-comes-from).

### Your own settings module

`DJANGO_SETTINGS_MODULE` chooses the settings file. A deployment can point it at its own module that starts with `from config.settings.production import *` and changes what it needs. This is standard Django. Settings that the app reads from the environment are listed in [Configuration variables](../reference/configuration.md).

## For each organisation

Each organisation can change these for itself, with no change to the code or the server settings.

| What | Where it is stored | Where it is changed |
|---|---|---|
| The vocabulary | `Organization.terminology` | **Terminology** page, at `/org/settings/terminology/`. See [Rename the vocabulary](../how-to/rename-the-vocabulary.md) |
| Name, logo, colours and support email | Fields on `Organization` | **Organisation settings** page, at `/org/settings/`. See [Change your organisation's name, logo and colours](../how-to/change-name-logo-and-colours.md) |
| Its own web address | `OrganizationDomain` | Django admin, or the `create_organization` command. See [Host several organisations](../hosting/multiple-organisations.md) |
| The Weekly Meeting agenda | `MeetingSegmentDefinition` rows | Django admin. `segments_for()` in `apps/meetings/segments.py` uses them in place of the default |
| The Vision and Delivery Board layout | `VisionPage`, `VisionSectionGroup` and `VisionSectionDefinition` rows | Django admin. `structure_for()` in `apps/vision/structure.py` uses them in place of the default |

These work in different ways:

- The vocabulary stores only the words an organisation changes. Every other word comes from the defaults in code, so a new default word in a later version reaches it.
- The Weekly Meeting agenda and the Vision and Delivery Board layout use the default in code until the organisation adds its first row. After that, the organisation has only its own rows, and later changes to the default do not reach it.
- The name, logo and colours are fields on `Organization`. A web address is one `OrganizationDomain` row.

## Not available

This version has no public API, no plug-in system and no setting for extra middleware. A program works through the same pages a person uses, or through the [management commands](../reference/management-commands.md).
