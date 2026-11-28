"""Permission catalog.

Permissions are capability-oriented rather than role-oriented. New user groups
(for example auditors) can be added by granting them a set of existing
permissions instead of editing every route.
"""

from enum import StrEnum

from app.domain.enums import UserRole


class Permission(StrEnum):
    ME_READ = "me:read"

    REQUESTS_SUBMIT = "requests:submit"
    REQUESTS_READ_OWN = "requests:read:own"
    REQUESTS_READ_PRACTICE = "requests:read:practice"
    REQUESTS_READ_ASSIGNED = "requests:read:assigned"
    REQUESTS_READ_ALL = "requests:read:all"

    QUEUE_READ = "queue:read"
    REQUESTS_CLAIM = "requests:claim"
    REQUESTS_DECIDE = "requests:decide"
    REQUESTS_ASSIGN = "requests:assign"


ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.MEMBER: frozenset(
        {
            Permission.ME_READ,
            Permission.REQUESTS_READ_OWN,
        }
    ),
    UserRole.PROVIDER: frozenset(
        {
            Permission.ME_READ,
            Permission.REQUESTS_SUBMIT,
            Permission.REQUESTS_READ_PRACTICE,
        }
    ),
    UserRole.REVIEWER: frozenset(
        {
            Permission.ME_READ,
            Permission.QUEUE_READ,
            Permission.REQUESTS_READ_ASSIGNED,
            Permission.REQUESTS_CLAIM,
            Permission.REQUESTS_DECIDE,
        }
    ),
    # Administrators are operationally omnipotent, but business invariants
    # (conflicts of interest, final decisions, coverage) still apply to them.
    UserRole.ADMIN: frozenset(Permission),
}


def permissions_for(role: UserRole) -> frozenset[Permission]:
    return ROLE_PERMISSIONS.get(role, frozenset())
