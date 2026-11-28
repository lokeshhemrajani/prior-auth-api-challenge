import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth.dependencies import Principal, require_permission
from app.auth.permissions import Permission
from app.domain.enums import UserRole
from app.errors import error_responses

router = APIRouter(prefix="/v1", tags=["identity"])


class MeResponse(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    role: UserRole
    permissions: list[Permission]
    practice_id: uuid.UUID | None
    member_id: uuid.UUID | None


@router.get("/me", response_model=MeResponse, responses=error_responses(401))
def get_me(
    principal: Annotated[Principal, Depends(require_permission(Permission.ME_READ))],
) -> MeResponse:
    """Return the authenticated caller and their effective permissions."""
    return MeResponse(
        id=principal.user_id,
        email=principal.email,
        display_name=principal.display_name,
        role=principal.role,
        permissions=sorted(principal.permissions, key=lambda item: item.value),
        practice_id=principal.practice_id,
        member_id=principal.member_id,
    )
