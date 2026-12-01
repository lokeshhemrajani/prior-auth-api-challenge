"""Submission-attempt recording and support lookup queries."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import Principal
from app.db.models import PriorAuthRequest, SubmissionAttempt
from app.domain.enums import SubmissionAttemptOutcome
from app.logging import get_correlation_id
from app.schemas.requests import RequestCreate, SubmissionAttemptView


def record_submission_attempt(
    db: Session,
    principal: Principal,
    payload: RequestCreate,
    *,
    outcome: SubmissionAttemptOutcome,
    request: PriorAuthRequest | None = None,
    errors: list[dict[str, Any]] | None = None,
) -> SubmissionAttempt:
    """Persist what an office submitted and how the filing decision went."""
    attempt = SubmissionAttempt(
        correlation_id=get_correlation_id(),
        outcome=outcome,
        request_id=request.id if request is not None else None,
        request_number=request.request_number if request is not None else None,
        actor_user_id=principal.user_id,
        practice_id=principal.practice_id,
        member_id=payload.member_id,
        date_of_service=payload.date_of_service,
        diagnosis_code=payload.diagnosis_code,
        procedures=[
            {
                "code_system": item.code_system.value,
                "code": item.code,
                "units": item.units,
            }
            for item in payload.procedures
        ],
        clinical_note_present=payload.clinical_note is not None,
        errors=errors,
    )
    db.add(attempt)
    return attempt


def list_submission_attempts(
    db: Session,
    *,
    correlation_id: str | None,
    request_number: str | None,
    outcome: SubmissionAttemptOutcome | None,
    limit: int,
    offset: int,
) -> tuple[list[SubmissionAttempt], bool]:
    stmt = select(SubmissionAttempt)
    if correlation_id is not None:
        stmt = stmt.where(SubmissionAttempt.correlation_id == correlation_id)
    if request_number is not None:
        stmt = stmt.where(SubmissionAttempt.request_number == request_number)
    if outcome is not None:
        stmt = stmt.where(SubmissionAttempt.outcome == outcome)

    stmt = (
        stmt.order_by(
            SubmissionAttempt.created_at.desc(), SubmissionAttempt.id.desc()
        )
        .offset(offset)
        .limit(limit + 1)
    )
    rows = list(db.scalars(stmt))
    return rows[:limit], len(rows) > limit


def submission_attempt_view(attempt: SubmissionAttempt) -> SubmissionAttemptView:
    return SubmissionAttemptView(
        id=attempt.id,
        correlation_id=attempt.correlation_id,
        outcome=attempt.outcome,
        request_id=attempt.request_id,
        request_number=attempt.request_number,
        actor_user_id=attempt.actor_user_id,
        practice_id=attempt.practice_id,
        member_id=attempt.member_id,
        date_of_service=attempt.date_of_service,
        diagnosis_code=attempt.diagnosis_code,
        procedures=attempt.procedures,
        clinical_note_present=attempt.clinical_note_present,
        errors=attempt.errors,
        created_at=attempt.created_at,
    )


def get_attempt(db: Session, attempt_id: uuid.UUID) -> SubmissionAttempt | None:
    return db.get(SubmissionAttempt, attempt_id)
