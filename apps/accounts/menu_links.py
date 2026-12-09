"""Extra links in the signed-in user's menu, set per deployment.

``EXTRA_USER_MENU_LINKS`` lets a deployment (typically one that adds its own
apps through ``EXTRA_INSTALLED_APPS``) put pages in the user menu without
overriding ``base.html``. The value is a JSON list, or a Python list when a
settings module sets it directly. Each entry is an object with:

``label``       text shown in the menu (required)
``url``         a URL name to reverse, or a path on this site starting with ``/`` (required)
``icon``        Bootstrap Icons class such as ``bi-life-preserver`` (optional)
``admin_only``  ``true`` to show the link to organisation admins only (optional)

An entry that cannot be used is left out of the menu and reported by the
system check below, so a typo never takes a page down. An entry with an
unknown key is left out too: a misspelt ``admin_only`` must not turn an
admin link into one everybody sees.
"""
import json
import re

from django.conf import settings
from django.core.checks import Warning, register
from django.urls import NoReverseMatch, reverse

ALLOWED_KEYS = {'label', 'url', 'icon', 'admin_only'}
ICON_RE = re.compile(r'[A-Za-z0-9_-]+( [A-Za-z0-9_-]+)*')
# Browsers drop tabs and newlines from a URL and read a backslash as "/", so
# any of these could turn a path into "//host", which is another site.
UNSAFE_PATH_RE = re.compile(r'[\x00-\x20\x7f\\]')


def _configured_entries():
    """Return ``(entries, problem)`` for the raw setting."""
    raw = getattr(settings, 'EXTRA_USER_MENU_LINKS', None)
    if not raw:
        return [], None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return [], 'is not valid JSON'
    if not isinstance(raw, (list, tuple)):
        return [], 'must be a list of objects'
    return list(raw), None


def _resolve_url(value):
    if value.startswith('/'):
        if value.startswith('//') or UNSAFE_PATH_RE.search(value):
            raise ValueError('must be a path on this site')
        return value
    try:
        return reverse(value)
    except NoReverseMatch:
        raise ValueError(f'"{value}" is not a URL name that reverses without arguments')


def _build_link(entry):
    if not isinstance(entry, dict):
        raise ValueError('must be an object')
    unknown = sorted(str(key) for key in set(entry) - ALLOWED_KEYS)
    if unknown:
        raise ValueError(f'has unknown key(s) {", ".join(unknown)}')
    label, url = entry.get('label'), entry.get('url')
    if not isinstance(label, str) or not label.strip():
        raise ValueError('needs a "label"')
    if not isinstance(url, str) or not url.strip():
        raise ValueError('needs a "url"')
    icon = entry.get('icon', '')
    if not isinstance(icon, str) or (icon and not ICON_RE.fullmatch(icon)):
        raise ValueError('"icon" must be one or more CSS class names')
    admin_only = entry.get('admin_only', False)
    if not isinstance(admin_only, bool):
        raise ValueError('"admin_only" must be true or false')
    return {
        'label': label.strip(),
        'url': _resolve_url(url.strip()),
        'icon': icon,
        'admin_only': admin_only,
    }


def load_menu_links():
    """Return ``(links, problems)``: the usable links and why the others were left out."""
    entries, problem = _configured_entries()
    if problem:
        return [], [f'EXTRA_USER_MENU_LINKS {problem}.']
    links, problems = [], []
    for position, entry in enumerate(entries, start=1):
        try:
            links.append(_build_link(entry))
        except ValueError as exc:
            problems.append(f'EXTRA_USER_MENU_LINKS entry {position} {exc}.')
    return links, problems


def get_user_menu_links(is_admin):
    """The links to show, leaving out admin-only ones unless ``is_admin``."""
    links, _ = load_menu_links()
    return [link for link in links if is_admin or not link['admin_only']]


@register()
def check_extra_user_menu_links(app_configs, **kwargs):
    _, problems = load_menu_links()
    return [
        Warning(
            problem,
            hint='The entry is left out of the user menu until it is corrected.',
            id='accounts.W001',
        )
        for problem in problems
    ]
