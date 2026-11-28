"""Development-only helpers for fake identity.

These endpoints make the seeded data usable with curl. They are disabled
outside local development and test environments.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.tokens import create_token
from app.config import Settings, get_settings
from app.db.models import User
from app.db.session import get_db
from app.domain.enums import UserRole
from app.errors import error_responses


def require_dev_mode(
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    if not settings.dev_endpoints_enabled:
        raise HTTPException(status_code=404, detail="Not found.")


router = APIRouter(
    prefix="/v1/dev",
    tags=["development"],
    dependencies=[Depends(require_dev_mode)],
)


class DevUserResponse(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    role: UserRole
    identity_subject: str


class DevTokenRequest(BaseModel):
    user_id: uuid.UUID


class DevTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: DevUserResponse


@router.get(
    "/users",
    response_model=list[DevUserResponse],
    responses=error_responses(404),
)
def list_dev_users(db: Annotated[Session, Depends(get_db)]) -> list[DevUserResponse]:
    users = db.scalars(
        select(User).where(User.is_active.is_(True)).order_by(User.role, User.email)
    ).all()
    return [
        DevUserResponse(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            role=user.role,
            identity_subject=user.identity_subject,
        )
        for user in users
    ]


@router.post(
    "/tokens",
    response_model=DevTokenResponse,
    responses=error_responses(404),
)
def create_dev_token(
    payload: DevTokenRequest,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DevTokenResponse:
    user = db.scalar(
        select(User).where(User.id == payload.user_id, User.is_active.is_(True))
    )
    if user is None:
        raise HTTPException(status_code=404, detail="No active user with that id.")

    token = create_token(
        subject=user.identity_subject,
        role=user.role,
        secret=settings.auth_secret,
        ttl_seconds=settings.auth_token_ttl_seconds,
    )
    return DevTokenResponse(
        access_token=token,
        expires_in=settings.auth_token_ttl_seconds,
        user=DevUserResponse(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            role=user.role,
            identity_subject=user.identity_subject,
        ),
    )
