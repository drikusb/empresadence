"""Error pages that say what happened, what is unaffected and what to do next.

Django's defaults for these are one bare line each ("Server Error (500)",
"Forbidden (403) CSRF verification failed"). The 404 and 403 pages need no
view of their own: Django renders ``404.html`` and ``403.html`` with the
request, so they extend ``base.html`` like any other page.
"""
import logging
import secrets

from django.http import HttpResponseForbidden, HttpResponseServerError
from django.template import loader

logger = logging.getLogger(__name__)

# No 0/O or 1/I/L, so a reference can be read out over the phone.
_REFERENCE_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'


def new_reference():
    return 'ERR-' + ''.join(secrets.choice(_REFERENCE_ALPHABET) for _ in range(6))


def _support_email(request):
    """The organisation's support address, or '' if it is not already to hand.

    This runs while another error is being handled, and the database may be
    the thing that failed. So it reads only what the request already holds
    (the organisation of a pinned hostname, or an active organisation some
    earlier code resolved), runs no query of its own and never raises.
    """
    try:
        org = getattr(request, 'host_org', None) or getattr(request, '_active_org', None)
        return (org.support_email if org is not None else '') or ''
    except Exception:
        return ''


def _user_id(request):
    """The signed-in user's id, or None. Never raises.

    ``request.user`` is lazy: reading it loads the session and the user, and
    with the database down that raises something ``getattr``'s default does
    not absorb.
    """
    try:
        return getattr(getattr(request, 'user', None), 'pk', None)
    except Exception:
        return None


def _log_safe(value):
    """A value from the request as one printable log field."""
    return str(value).encode('unicode_escape').decode('ascii')[:500]


# Shown only if 500.html itself cannot be rendered.
_LAST_RESORT = (
    '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">'
    "<title>We couldn't show that page</title></head><body>"
    "<h1>We couldn't show that page</h1>"
    '<p>The page could not be shown because of a technical issue on our end. '
    'It is not something you did. Please try again in a minute. If it happens again, '
    "tell one of your organisation's admins and quote reference {reference}.</p>"
    '</body></html>'
)


def server_error(request, template_name='500.html'):
    """An unexpected fault: say so plainly and give a reference that is also in the log.

    Django logs the traceback itself under ``django.request``. The line
    written here sits beside it and ties the reference the person quotes to
    the path and the user id. No name or email address is logged.
    """
    reference = new_reference()
    logger.error(
        'Server error ref=%s method=%s path=%s user=%s',
        reference, _log_safe(request.method), _log_safe(request.path), _user_id(request),
    )
    context = {'reference': reference, 'support_email': _support_email(request)}
    # 500.html is self-contained on purpose (no base template, no static tag,
    # no context processors), so it still renders when those are what broke.
    try:
        body = loader.render_to_string(template_name, context)
    except Exception:
        body = _LAST_RESORT.format(reference=reference)
    return HttpResponseServerError(body)


def csrf_failure(request, reason='', template_name='403_csrf.html'):
    """A form sent with a missing or expired security token.

    For a real person this nearly always means the page sat open past the end
    of their session, or they signed in or out in another tab. Django logs
    the technical reason itself under ``django.security.csrf``.
    """
    return HttpResponseForbidden(loader.render_to_string(template_name, {}, request))
