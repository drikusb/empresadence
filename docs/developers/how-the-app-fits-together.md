---
description: How the Empresadence code is laid out. The Django apps and what each owns, the code names behind the product words, how a request finds its organisation and team, and where branding and vocabulary come from.
---

# How the app fits together

Empresadence is one Django project with a PostgreSQL database. Each module is a Django app under `apps/`. Templates live in `templates/`, one folder for each app. There is no JavaScript build step.

Your organisation may have renamed some words. This page uses the default names. See the [glossary](../reference/glossary.md).

For how organisations, teams and roles look to a person using the app, read [How organisations, teams and roles fit together](../explanation/organisations-teams-and-roles.md) first. This page describes the code behind it.

## The apps and what each owns

| App | What it owns | Main models |
|---|---|---|
| `apps.accounts` | Organisations, their domains, teams, memberships, invitations and user profiles. Also the scoping helpers, the vocabulary, branding, two-step sign-in, export and import, search, the Dashboard and the error pages | `Organization`, `OrganizationDomain`, `Team`, `Membership`, `OrganizationInvitation`, `UserProfile` |
| `apps.audit` | The audit log | `AuditEvent` |
| `apps.rocks` | Priorities, their Steps, check-ins and dependencies | `Rock`, `RockMilestone`, `RockCheckin`, `RockDependency` |
| `apps.issues` | Blockers and their history | `Issue`, `IssueActivity` |
| `apps.todos` | Actions | `ToDo` |
| `apps.scorecards` | Metrics Boards, their metrics and the weekly numbers | `Scorecard`, `ScorecardMetric`, `ScorecardEntry` |
| `apps.vision` | The Vision and Delivery Board, its Values and its layout | `VTO`, `VTOCoreValue`, `VTOSection`, `VTOSectionHistory`, `VisionPage`, `VisionSectionGroup`, `VisionSectionDefinition` |
| `apps.accountability` | The Org Chart | `AccountabilityNode`, `AccountabilityRole` |
| `apps.meetings` | Weekly Meetings and their agenda | `Meeting`, `MeetingSegmentDefinition`, `MeetingNote`, `SegueEntry`, `Headline`, `MeetingRating` |
| `apps.notifications` | The daily emails and each person's email choices | `NotificationPreference` |

`config/settings/` holds `base.py`, `development.py` and `production.py`. `config/urls.py` mounts each app under its own address, such as `/rocks/` for `apps.rocks`.

The `apps.vision` app keeps the app label `vto`. `apps/vision/apps.py` explains why: the label is stored in every migration record, so renaming it would need a database change on every installation.

## Code names and product words

The code keeps older names for its models, addresses and vocabulary keys. The interface shows the default words, or the words the organisation chose. Never show a code name to a person.

| Product word | Model | Address | Vocabulary key |
|---|---|---|---|
| Priority | `Rock` | `/rocks/` | `rock` |
| Step | `RockMilestone` | `/rocks/milestones/` | `milestone` |
| Action | `ToDo` | `/todos/` | `todo` |
| Blocker | `Issue` | `/issues/` | `issue` |
| Metrics Board | `Scorecard` | `/scorecards/` | `scorecard` |
| Weekly Meeting | `Meeting` | `/meetings/` | `meeting` |
| Vision and Delivery Board | `VTO` | `/vision/` | `vto` |
| Value | `VTOCoreValue` | `/vision/core-values/` | `core_value` |
| Org Chart | `AccountabilityNode` tree | `/accountability/` | `accountability_chart` |
| Role (one box on the Org Chart) | `AccountabilityNode` | `/accountability/nodes/` | `seat` |
| Update | `Headline` | None of its own | `headline` |
| Check-in at the start of a Weekly Meeting | `SegueEntry` | None of its own | `segue` |

Two names often cause confusion:

- A Role on the Org Chart is an `AccountabilityNode`. An `AccountabilityRole` is one duty listed inside that box, such as "Safety" or "Crew rota" for the Operations Lead in the Harbour Lights data.
- `Membership.role` is a person's role in the organisation: `admin`, `leader` or `member`. It has nothing to do with the Org Chart.

## How a request finds its organisation

Every page works inside one organisation. Two pieces of code decide which one.

### The domain middleware

`OrganizationDomainMiddleware` in `apps/accounts/middleware.py` runs on every request. It looks up the hostname in `OrganizationDomain`.

- If the hostname belongs to an organisation, it sets `request.host_org` to that organisation and `request.org_domain` to the matching record.
- If not, both are `None`.
- Requests to `/healthz/` skip the lookup, so the health check does not need the database.

On a hostname that belongs to an organisation, a signed-in person who is neither a member nor a site administrator gets a 403 page. The paths in `OPEN_PATH_PREFIXES` stay open to them: `/accounts/`, `/admin/` and `/healthz/`.

### The active organisation

`get_active_org(request)` in `apps/accounts/scoping.py` returns the organisation the request works in:

1. If `request.host_org` is set, it returns that organisation, as long as the person is a member or a site administrator. Otherwise it returns `None`.
2. If the session holds `active_org_id` and the person is a member of that organisation, it returns that one.
3. Otherwise it returns the person's first organisation and stores it in the session.

The result is kept on the request, so calling it many times costs one lookup.

The organisation switcher in the navigation bar posts to `/org/<pk>/switch/`. `OrgSwitchView` checks that the person is a member, then calls `set_active_org()`. That stores the new organisation and clears the active team. On a hostname that belongs to an organisation, the switcher offers only that organisation.

For example, Ada Marsh (`ada`) is an Admin of Harbour Lights. With the demo data loaded on `localhost`, Harbour Lights has no domain record, so `request.host_org` is `None` and her session decides. If Harbour Lights had a domain record for its own hostname, every request on that hostname would use Harbour Lights.

## How a request finds its team

`get_active_team(request)` returns one team from the active organisation:

1. If the session holds `active_team_id` and the person is in that team, it returns that team.
2. Otherwise it returns the person's first team in the organisation, in name order, and stores it in the session.

People belong to teams through `UserProfile.teams`. A `Team` reaches its members through `team.members`, which gives profiles.

The team switcher posts to `/teams/<pk>/switch/`, handled by `TeamSwitchView`.

In the demo data, Tom Reyes (`tom`) is only in Operations, so his active team is always Operations. Priyanka Nair (`priyanka`) is in Leadership and Operations. Until she switches, her active team is Leadership, because it comes first by name.

## Scoping helpers

`apps/accounts/scoping.py` holds the helpers every view uses to stay inside the active organisation and team.

| Helper | What it does |
|---|---|
| `get_active_org(request)` | The active organisation, as described above |
| `get_active_team(request)` | The active team, as described above |
| `set_active_org(request, org)` | Stores a new active organisation and clears the active team |
| `get_user_orgs(user)` | The organisations the user is a member of |
| `is_org_admin(user, org)` | `True` for an Admin of `org` and for a site administrator |
| `OrgScopedMixin` | For generic detail, update and delete views. Filters `get_queryset()` to the active organisation through `org_lookup` |
| `get_org_object_or_404(request, model, org_lookup=..., **kwargs)` | For plain `View` classes. Like `get_object_or_404`, limited to the active organisation |
| `get_assignable_teams(user, org)` | The teams a person can file a record under: their own teams, or every team for an Admin |
| `TeamPickerMixin` | Turns a form's `team` field into a choice of those teams |

`org_lookup` is the ORM path from the model to its organisation. The default is `team__organization`. These are the paths the existing views use:

| Model | Path to the organisation |
|---|---|
| `Rock`, `ToDo`, `Scorecard`, `Meeting` | `team__organization` (the default) |
| `Issue` | `originating_team__organization` |
| `RockMilestone` | `rock__team__organization` |
| `ScorecardMetric` | `scorecard__team__organization` |
| `ScorecardEntry` | `metric__scorecard__team__organization` |
| `VTOCoreValue` | `vto__organization` |
| `Team` | `organization` |

`AdminRequiredMixin` in `apps/accounts/views.py` limits a view to Admins of the active organisation. It uses `is_org_admin()`.

`apps/accounts/team_scope.py` holds the shared code for the **All teams** switch on the Dashboard, the Priorities page and the Metrics Boards page. `get_scope()` reads `?scope=team` or `?scope=all` and keeps the choice in the session. `get_visible_teams()` returns the teams whose records the person may list.

The organisation isolation tests check this scoping for every address that reaches a record by its primary key. See [Testing](testing.md#isolation-tests).

## Where the vocabulary comes from

The default words are in `TERMS` in `apps/accounts/terminology.py`. An organisation stores only the words it changes, in `Organization.terminology`, a JSON field. For example, `{"issue": "Obstacle", "issues": "Obstacles"}`.

| Where | How to get a word |
|---|---|
| Templates | `{{ terms.rock }}` and `{{ terms.rocks }}`, from the `terminology` context processor |
| Templates, by count | `{% load terms %}`, then `{% term 'rock' count=n %}` |
| Python, in a view | `get_terms(request).rock` |
| Python, with no request | `terms_for(org).rock` |

`get_terms(request)` uses the active organisation for a signed-in person, and `request.host_org` otherwise. The `{% term %}` tag falls back to the defaults when the template has no `terms`, as in emails.

Each key has a plural key: `rock` and `rocks`, `todo` and `todos`. A key that already ends in "s" adds `_plural`, so the plural of `ids` is `ids_plural`.

## Where branding comes from

`apps/accounts/branding.py` builds a `Brand` from an organisation. It has the name, tagline, logo, favicon, colours, navigation bar style, support email and footer credit. With no organisation, `default_brand()` uses the `BRAND_NAME` and `FOOTER_CREDIT` variables.

The `branding` context processor puts `brand` in every template. It uses `request.host_org` first, so the sign-in page on an organisation's own hostname carries its branding. For a signed-in person on another hostname, it uses the active organisation.

## The context processors

`config/settings/base.py` adds three context processors from `apps/accounts/context_processors.py`:

| Context processor | What it adds |
|---|---|
| `active_context` | For a signed-in person: `active_org`, `user_orgs`, `active_team`, `user_teams`, `is_active_org_admin` and `extra_user_menu_links` |
| `branding` | `brand`, on every request |
| `terminology` | `terms`, on every request |

`templates/base.html` uses all of them: `brand.name` in the title and navigation bar, `terms` in the menus, and `extra_user_menu_links` in the user menu.

## Other shared parts

- **Meeting agenda.** `apps/meetings/segments.py` holds the default agenda. `segments_for(organization)` returns an organisation's own agenda if it has one. A meeting copies its agenda when it is created, into `Meeting.agenda`.
- **Vision and Delivery Board layout.** `apps/vision/structure.py` holds the default layout. `structure_for(organization)` returns an organisation's own layout if it has one.
- **Audit log.** Call `record()` in `apps/audit/services.py` to write an `AuditEvent`. A failed write is logged and does not stop the action it describes.
- **Export and import.** `apps/accounts/portability/` writes and reads organisation archives. `collect()` in `export.py` finds every model in the apps listed in `PORTABLE_APPS` that links to an organisation, so a new model in one of those apps is exported without more code.

## Related pages

- [Add a feature, start to finish](add-a-feature.md)
- [Extension points](extension-points.md)
- [Rename the vocabulary](../how-to/rename-the-vocabulary.md)
- [Host several organisations](../hosting/multiple-organisations.md)
