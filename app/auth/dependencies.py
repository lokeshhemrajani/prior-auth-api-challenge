"""Authentication and authorization dependencies."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.permissions import Permission, permissions_for
from app.auth.tokens import TokenError, decode_token
from app.config import get_settings
from app.db.models import Member, User
from app.db.session import get_db
from app.domain.enums import UserRole

bearer_scheme = HTTPBearer(auto_error=False, description="Fake identity token")


@dataclass(frozen=True)
class Principal:
    """The authenticated caller, resolved from the database."""

    user_id: uuid.UUID
    identity_subject: str
    email: str
    display_name: str
    role: UserRole
    practice_id: uuid.UUID | None
    member_id: uuid.UUID | None
    permissions: frozenset[Permission]

    def has(self, permission: Permission) -> bool:
        return permission in self.permissions


def _unauthorized(detail: str = "Invalid or missing bearer token.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()

    settings = get_settings()
    try:
        payload = decode_token(token=credentials.credentials, secret=settings.auth_secret)
    except TokenError as exc:
        raise _unauthorized() from exc

    user = db.scalar(select(User).where(User.identity_subject == payload.sub))
    if user is None or not user.is_active:
        raise _unauthorized()

    member_id = db.scalar(select(Member.id).where(Member.user_id == user.id))
    return Principal(
        user_id=user.id,
        identity_subject=user.identity_subject,
        email=user.email,
        display_name=user.display_name,
        # The token only authenticates the subject. The database role wins, so
        # a stale token cannot preserve permissions a user no longer has.
        role=user.role,
        practice_id=user.practice_id,
        member_id=member_id,
        permissions=permissions_for(user.role),
    )


def require_permission(permission: Permission) -> Callable[..., Principal]:
    """Build a route dependency that enforces a single capability."""

    def dependency(
        principal: Annotated[Principal, Depends(get_current_principal)],
    ) -> Principal:
        if not principal.has(permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )
        return principal

    return dependency
