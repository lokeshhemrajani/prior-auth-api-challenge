"""Request submission and filing-time validation.

Validation deliberately collects every error before returning so an office is
told everything it needs to fix in one round trip. Accepted and rejected
attempts are persisted for support lookup and are also logged with the
correlation ID returned to the caller.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app.auth.dependencies import Principal
from app.db.models import (
    AuditEvent,
    ClinicalNote,
    Coverage,
    Member,
    PatientPracticeLink,
    Practice,
    PriorAuthRequest,
    RequestedProcedure,
)
from app.domain.enums import AuditAction, RequestStatus, SubmissionAttemptOutcome
from app.logging import get_correlation_id
from app.schemas.requests import RequestCreate
from app.services.errors import ValidationIssue, WorkflowError
from app.services.numbers import next_request_number
from app.services.submission_attempts import record_submission_attempt

SUBMISSION_WINDOW_DAYS = 365


class SubmissionRejected(WorkflowError):
    def __init__(self, issues: list[ValidationIssue]) -> None:
        super().__init__(
            status_code=422,
            code="submission_rejected",
            detail="Correct the listed fields and resubmit the request.",
            issues=issues,
        )


def business_today(practice: Practice, now: datetime | None = None) -> date:
    try:
        timezone = ZoneInfo(practice.timezone)
    except ZoneInfoNotFoundError as exc:
        raise SubmissionRejected(
            [
                ValidationIssue(
                    field="practice_id",
                    code="practice_timezone_invalid",
                    message="The practice timezone is not configured correctly.",
                )
            ]
        ) from exc
    current = now or datetime.now(UTC)
    return current.astimezone(timezone).date()


def find_active_coverage(
    db: Session, *, member_id: uuid.UUID, service_date: date
) -> Coverage | None:
    return db.scalar(
        select(Coverage)
        .where(
            Coverage.member_id == member_id,
            Coverage.effective_date <= service_date,
            or_(
                Coverage.termination_date.is_(None),
                Coverage.termination_date >= service_date,
            ),
        )
        .order_by(Coverage.effective_date.desc())
        .limit(1)
    )


def submit_request(
    db: Session,
    principal: Principal,
    payload: RequestCreate,
    *,
    now: datetime | None = None,
    today: date | None = None,
) -> PriorAuthRequest:
    issues: list[ValidationIssue] = []

    practice = (
        db.get(Practice, principal.practice_id)
        if principal.practice_id is not None
        else None
    )
    if practice is None:
        issues.append(
            ValidationIssue(
                field="practice_id",
                code="practice_not_found",
                message="Your account is not linked to a valid practice.",
            )
        )

    member = db.get(Member, payload.member_id)
    if member is None:
        issues.append(
            ValidationIssue(
                field="member_id",
                code="member_not_found",
                message="No member exists with that ID.",
            )
        )
    elif practice is not None:
        linked = db.scalar(
            select(
                exists().where(
                    PatientPracticeLink.member_id == member.id,
                    PatientPracticeLink.practice_id == practice.id,
                )
            )
        )
        if not linked:
            issues.append(
                ValidationIssue(
                    field="member_id",
                    code="member_not_linked_to_practice",
                    message="This member is not linked to your practice.",
                )
            )

    business_date = today or (business_today(practice) if practice else date.today())
    date_issues = False
    if payload.date_of_service < business_date:
        date_issues = True
        issues.append(
            ValidationIssue(
                field="date_of_service",
                code="date_of_service_in_past",
                message=(
                    "Date of service cannot be in the past. "
                    "Retrospective requests are not accepted."
                ),
            )
        )
    elif payload.date_of_service > business_date + timedelta(
        days=SUBMISSION_WINDOW_DAYS
    ):
        date_issues = True
        issues.append(
            ValidationIssue(
                field="date_of_service",
                code="date_of_service_too_far_out",
                message="Date of service cannot be more than 365 days in the future.",
            )
        )

    coverage: Coverage | None = None
    if member is not None and not date_issues:
        coverage = find_active_coverage(
            db, member_id=member.id, service_date=payload.date_of_service
        )
        if coverage is None:
            issues.append(
                ValidationIssue(
                    field="date_of_service",
                    code="no_active_coverage",
                    message="The member has no active coverage on the date of service.",
                )
            )

    if issues:
        raise SubmissionRejected(issues)

    assert practice is not None
    assert member is not None
    submitted_at = now or datetime.now(UTC)

    request = PriorAuthRequest(
        request_number=next_request_number(db, submitted_at),
        member=member,
        practice=practice,
        submitted_by_user_id=principal.user_id,
        coverage=coverage,
        diagnosis_code=payload.diagnosis_code,
        date_of_service=payload.date_of_service,
        status=RequestStatus.SUBMITTED,
        submitted_at=submitted_at,
    )
    db.add(request)
    db.flush()

    for item in payload.procedures:
        request.procedures.append(
            RequestedProcedure(
                code_system=item.code_system,
                code=item.code,
                description=item.description,
                units=item.units,
            )
        )

    if payload.clinical_note is not None:
        db.add(
            ClinicalNote(
                request=request,
                body=payload.clinical_note,
                author_user_id=principal.user_id,
            )
        )

    db.add(
        AuditEvent(
            request_id=request.id,
            actor_user_id=principal.user_id,
            action=AuditAction.REQUEST_SUBMITTED.value,
            details={
                "request_number": request.request_number,
                "member_id": str(member.id),
                "practice_id": str(practice.id),
                "coverage_id": str(coverage.id) if coverage else None,
                "diagnosis_code": payload.diagnosis_code,
                "date_of_service": payload.date_of_service.isoformat(),
                "procedures": [
                    {
                        "code_system": item.code_system.value,
                        "code": item.code,
                        "units": item.units,
                    }
                    for item in payload.procedures
                ],
            },
            correlation_id=get_correlation_id(),
        )
    )
    record_submission_attempt(
        db,
        principal,
        payload,
        outcome=SubmissionAttemptOutcome.ACCEPTED,
        request=request,
    )

    db.flush()
    return request
