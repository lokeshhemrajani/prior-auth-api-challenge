"""Resource-level authorization policies.

Route guards answer "can this role call this endpoint?". These functions answer
"can this caller touch this particular request?". They are deliberately pure
where possible and take a session only when a relationship lookup is needed.
"""

import uuid

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.auth.dependencies import Principal
from app.auth.permissions import Permission
from app.db.models import (
    PatientPracticeLink,
    PriorAuthRequest,
    ReviewerPatientRelationship,
    User,
)
from app.domain.enums import RequestStatus, UserRole


def is_reviewer_conflicted(
    db: Session, *, reviewer_id: uuid.UUID, member_id: uuid.UUID
) -> bool:
    """A reviewer must never act on a request for a patient they treat."""
    return bool(
        db.scalar(
            select(
                exists().where(
                    ReviewerPatientRelationship.reviewer_id == reviewer_id,
                    ReviewerPatientRelationship.member_id == member_id,
                )
            )
        )
    )


def can_read_request(principal: Principal, request: PriorAuthRequest) -> bool:
    if principal.has(Permission.REQUESTS_READ_ALL):
        return True
    if (
        principal.has(Permission.REQUESTS_READ_OWN)
        and principal.member_id is not None
        and request.member_id == principal.member_id
    ):
        return True
    if (
        principal.has(Permission.REQUESTS_READ_PRACTICE)
        and principal.practice_id is not None
        and request.practice_id == principal.practice_id
    ):
        return True
    return principal.has(Permission.REQUESTS_READ_ASSIGNED) and any(
        assignment.reviewer_id == principal.user_id
        and assignment.ended_at is None
        for assignment in request.assignments
    )


def can_submit_for_member(
    db: Session, principal: Principal, *, member_id: uuid.UUID
) -> bool:
    if not principal.has(Permission.REQUESTS_SUBMIT) or principal.practice_id is None:
        return False
    return bool(
        db.scalar(
            select(
                exists().where(
                    PatientPracticeLink.member_id == member_id,
                    PatientPracticeLink.practice_id == principal.practice_id,
                )
            )
        )
    )


def can_claim_request(
    db: Session, principal: Principal, request: PriorAuthRequest
) -> bool:
    if not principal.has(Permission.REQUESTS_CLAIM):
        return False
    if request.status != RequestStatus.SUBMITTED or request.active_assignment is not None:
        return False
    return not is_reviewer_conflicted(
        db, reviewer_id=principal.user_id, member_id=request.member_id
    )


def can_decide_request(
    db: Session, principal: Principal, request: PriorAuthRequest
) -> bool:
    if not principal.has(Permission.REQUESTS_DECIDE) or request.is_final():
        return False
    if is_reviewer_conflicted(
        db, reviewer_id=principal.user_id, member_id=request.member_id
    ):
        return False

    if principal.role == UserRole.ADMIN:
        return True

    assignment = request.active_assignment
    return assignment is not None and assignment.reviewer_id == principal.user_id


def can_assign_reviewer(
    db: Session,
    principal: Principal,
    request: PriorAuthRequest,
    reviewer: User,
) -> bool:
    if not principal.has(Permission.REQUESTS_ASSIGN) or request.is_final():
        return False
    if reviewer.role != UserRole.REVIEWER or not reviewer.is_active:
        return False
    if reviewer.id == request.submitted_by_user_id:
        return False
    return not is_reviewer_conflicted(
        db, reviewer_id=reviewer.id, member_id=request.member_id
    )
