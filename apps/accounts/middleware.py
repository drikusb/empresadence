"""Pin a request to the organisation that owns its hostname.

Each organisation may register one or more hostnames (OrganizationDomain). When
a request arrives on one of them, ``request.host_org`` is that organisation and
the rest of the app treats it as the active one regardless of the session. On
an unmapped host both attributes are None and the session switcher applies.
"""
from django.core.exceptions import DisallowedHost, PermissionDenied

from .models import Membership, OrganizationDomain

# Paths a non-member may still reach on a pinned host, so they can log in,
# reset a password, log out, use the Django admin or answer a health check.
OPEN_PATH_PREFIXES = ('/accounts/', '/admin/', '/healthz/')

# The health check must not depend on the database, so a database outage is
# reported by the probe itself instead of failing in this middleware.
SKIP_PATH_PREFIXES = ('/healthz/',)


def request_hostname(request):
    try:
        host = request.get_host()
    except DisallowedHost:
        return None
    return host.split(':')[0].lower()


class OrganizationDomainMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith(SKIP_PATH_PREFIXES):
            request.org_domain = None
            request.host_org = None
            return self.get_response(request)
        request.org_domain = self.resolve(request_hostname(request))
        request.host_org = request.org_domain.organization if request.org_domain else None
        if request.host_org is not None and self.is_locked_out(request):
            # 403.html reads this to explain that the whole address is closed to
            # this account, as distinct from one page or action being limited.
            request.locked_out_of_org = True
            raise PermissionDenied('You do not have access to this organisation.')
        return self.get_response(request)

    @staticmethod
    def resolve(hostname):
        if not hostname:
            return None
        return (
            OrganizationDomain.objects
            .select_related('organization')
            .filter(hostname=OrganizationDomain.normalize(hostname))
            .first()
        )

    @staticmethod
    def is_locked_out(request):
        user = request.user
        if not user.is_authenticated or user.is_superuser:
            return False
        if request.path.startswith(OPEN_PATH_PREFIXES):
            return False
        return not Membership.objects.filter(user=user, organization=request.host_org).exists()
