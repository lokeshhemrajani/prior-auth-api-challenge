import pytest

from app.auth.permissions import Permission, permissions_for
from app.domain.enums import UserRole


def test_admin_has_every_permission() -> None:
    assert permissions_for(UserRole.ADMIN) == frozenset(Permission)


@pytest.mark.parametrize(
    ("role", "permission"),
    [
        (UserRole.MEMBER, Permission.REQUESTS_READ_OWN),
        (UserRole.PROVIDER, Permission.REQUESTS_SUBMIT),
        (UserRole.PROVIDER, Permission.REQUESTS_READ_PRACTICE),
        (UserRole.REVIEWER, Permission.QUEUE_READ),
        (UserRole.REVIEWER, Permission.REQUESTS_CLAIM),
        (UserRole.REVIEWER, Permission.REQUESTS_DECIDE),
        (UserRole.REVIEWER, Permission.REQUESTS_READ_ASSIGNED),
        (UserRole.ADMIN, Permission.REQUESTS_READ_ALL),
        (UserRole.ADMIN, Permission.REQUESTS_ASSIGN),
        (UserRole.ADMIN, Permission.REQUESTS_DECIDE),
    ],
)
def test_expected_permissions(role: UserRole, permission: Permission) -> None:
    assert permission in permissions_for(role)


@pytest.mark.parametrize(
    ("role", "permission"),
    [
        (UserRole.MEMBER, Permission.REQUESTS_READ_ALL),
        (UserRole.MEMBER, Permission.REQUESTS_DECIDE),
        (UserRole.PROVIDER, Permission.REQUESTS_DECIDE),
        (UserRole.PROVIDER, Permission.REQUESTS_READ_ALL),
        (UserRole.REVIEWER, Permission.REQUESTS_READ_ALL),
        (UserRole.REVIEWER, Permission.REQUESTS_READ_PRACTICE),
        (UserRole.REVIEWER, Permission.REQUESTS_SUBMIT),
    ],
)
def test_unexpected_permissions_are_not_granted(
    role: UserRole, permission: Permission
) -> None:
    assert permission not in permissions_for(role)
