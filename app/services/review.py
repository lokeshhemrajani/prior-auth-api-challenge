"""Reviewer and administrator workflow operations."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import Session, selectinload

from app.auth.dependencies import Principal
from app.db.models import (
    AuditEvent,
    PriorAuthRequest,
    ProcedureDecision,
    RequestAssignment,
    RequestedProcedure,
    ReviewerPatientRelationship,
    User,
)
from app.domain.enums import (
    AssignmentEndReason,
    AuditAction,
    DecisionOutcome,
    RequestStatus,
    UserRole,
)
from app.logging import get_correlation_id
from app.policies.requests import (
    can_decide_request,
    is_reviewer_conflicted,
)
from app.schemas.requests import DecisionSubmission
from app.services.errors import ValidationIssue, WorkflowError
from app.services.pagination import CursorError, decode_cursor, encode_cursor


def _locked_request(db: Session, request_id: uuid.UUID) -> PriorAuthRequest:
    request = db.scalar(
        select(PriorAuthRequest)
        .where(PriorAuthRequest.id == request_id)
        .with_for_update()
    )
    if request is None:
        raise WorkflowError(
            status_code=404,
            code="request_not_found",
            detail="Request not found.",
        )
    return request


def _conflict_error() -> WorkflowError:
    return WorkflowError(
        status_code=403,
        code="reviewer_conflict",
        detail="You treat this patient and cannot review this request.",
    )


def get_queue(
    db: Session,
    principal: Principal,
    *,
    limit: int,
    cursor: str | None,
) -> tuple[list[PriorAuthRequest], str | None]:
    stmt = (
        select(PriorAuthRequest)
        .options(
            selectinload(PriorAuthRequest.member),
            selectinload(PriorAuthRequest.practice),
            selectinload(PriorAuthRequest.procedures).selectinload(
                RequestedProcedure.decision
            ),
        )
        .where(
            PriorAuthRequest.status == RequestStatus.SUBMITTED,
            ~exists().where(
                RequestAssignment.request_id == PriorAuthRequest.id,
                RequestAssignment.ended_at.is_(None),
            ),
            ~exists().where(
                ReviewerPatientRelationship.reviewer_id == principal.user_id,
                ReviewerPatientRelationship.member_id == PriorAuthRequest.member_id,
            ),
        )
    )

    if cursor is not None:
        try:
            cursor_time, cursor_id = decode_cursor(cursor)
        except CursorError as exc:
            raise WorkflowError(
                status_code=422,
                code="invalid_cursor",
                detail="The pagination cursor is invalid.",
                issues=[
                    ValidationIssue(
                        field="cursor",
                        code="invalid_cursor",
                        message="Use the next_cursor value returned by this endpoint.",
                    )
                ],
            ) from exc
        stmt = stmt.where(
            or_(
                PriorAuthRequest.submitted_at > cursor_time,
                and_(
                    PriorAuthRequest.submitted_at == cursor_time,
                    PriorAuthRequest.id > cursor_id,
                ),
            )
        )

    stmt = stmt.order_by(
        PriorAuthRequest.submitted_at.asc(), PriorAuthRequest.id.asc()
    ).limit(limit + 1)
    rows = list(db.scalars(stmt))

    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = (
        encode_cursor(items[-1].submitted_at, items[-1].id)
        if has_more and items
        else None
    )
    return items, next_cursor


def claim_request(
    db: Session,
    principal: Principal,
    request_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> None:
    request = _locked_request(db, request_id)

    if is_reviewer_conflicted(
        db, reviewer_id=principal.user_id, member_id=request.member_id
    ):
        raise _conflict_error()

    if request.status != RequestStatus.SUBMITTED or request.active_assignment is not None:
        raise WorkflowError(
            status_code=409,
            code="request_not_claimable",
            detail="This request has already been claimed or is no longer open.",
        )

    claimed_at = now or datetime.now(UTC)
    request.status = RequestStatus.IN_REVIEW
    assignment_id = uuid.uuid4()
    assignment = RequestAssignment(
        id=assignment_id,
        request=request,
        reviewer_id=principal.user_id,
        assigned_by_user_id=principal.user_id,
        assigned_at=claimed_at,
    )
    db.add(assignment)
    db.add(
        AuditEvent(
            request_id=request.id,
            actor_user_id=principal.user_id,
            action=AuditAction.REQUEST_CLAIMED.value,
            details={
                "reviewer_id": str(principal.user_id),
                "assignment_id": str(assignment_id),
            },
            correlation_id=get_correlation_id(),
        )
    )
    db.flush()


def assign_request(
    db: Session,
    principal: Principal,
    request_id: uuid.UUID,
    *,
    reviewer_id: uuid.UUID,
    override_reason: str | None,
    now: datetime | None = None,
) -> None:
    request = _locked_request(db, request_id)

    if request.is_final():
        raise WorkflowError(
            status_code=409,
            code="request_final",
            detail="A decision has already been submitted for this request.",
        )

    reviewer = db.get(User, reviewer_id)
    if reviewer is None:
        raise WorkflowError(
            status_code=422,
            code="invalid_assignment",
            detail="The reviewer could not be assigned.",
            issues=[
                ValidationIssue(
                    field="reviewer_id",
                    code="reviewer_not_found",
                    message="No user exists with that ID.",
                )
            ],
        )

    if (
        reviewer.role != UserRole.REVIEWER
        or not reviewer.is_active
        or reviewer.reviewer_profile is None
        or reviewer.id == request.submitted_by_user_id
    ):
        raise WorkflowError(
            status_code=422,
            code="invalid_assignment",
            detail="The reviewer could not be assigned.",
            issues=[
                ValidationIssue(
                    field="reviewer_id",
                    code="reviewer_not_assignable",
                    message="Only an active reviewer with a clinician profile can be assigned.",
                )
            ],
        )

    if is_reviewer_conflicted(
        db, reviewer_id=reviewer.id, member_id=request.member_id
    ):
        raise WorkflowError(
            status_code=422,
            code="invalid_assignment",
            detail="The reviewer could not be assigned.",
            issues=[
                ValidationIssue(
                    field="reviewer_id",
                    code="reviewer_conflict",
                    message="This reviewer treats the member and cannot review the request.",
                )
            ],
        )

    active = request.active_assignment
    if active is not None and active.reviewer_id == reviewer.id:
        raise WorkflowError(
            status_code=409,
            code="already_assigned",
            detail="This request is already assigned to that reviewer.",
        )

    if active is not None and not override_reason:
        raise WorkflowError(
            status_code=422,
            code="invalid_assignment",
            detail="A reassignment requires an override reason.",
            issues=[
                ValidationIssue(
                    field="override_reason",
                    code="override_reason_required",
                    message="Explain why the request is being reassigned.",
                )
            ],
        )

    assigned_at = now or datetime.now(UTC)
    previous_reviewer_id = active.reviewer_id if active is not None else None
    if active is not None:
        active.ended_at = assigned_at
        active.end_reason = AssignmentEndReason.REASSIGNED

    request.status = RequestStatus.IN_REVIEW
    assignment_id = uuid.uuid4()
    assignment = RequestAssignment(
        id=assignment_id,
        request=request,
        reviewer_id=reviewer.id,
        assigned_by_user_id=principal.user_id,
        assigned_at=assigned_at,
    )
    db.add(assignment)
    db.add(
        AuditEvent(
            request_id=request.id,
            actor_user_id=principal.user_id,
            action=(
                AuditAction.REQUEST_REASSIGNED.value
                if active is not None
                else AuditAction.REQUEST_ASSIGNED.value
            ),
            details={
                "assignment_id": str(assignment_id),
                "reviewer_id": str(reviewer.id),
                "previous_reviewer_id": str(previous_reviewer_id)
                if previous_reviewer_id
                else None,
                "override_reason": override_reason,
            },
            correlation_id=get_correlation_id(),
        )
    )
    db.flush()


def decide_request(
    db: Session,
    principal: Principal,
    request_id: uuid.UUID,
    payload: DecisionSubmission,
    *,
    now: datetime | None = None,
) -> None:
    request = _locked_request(db, request_id)

    if request.is_final():
        raise WorkflowError(
            status_code=409,
            code="request_final",
            detail="A decision has already been submitted for this request.",
        )

    if is_reviewer_conflicted(
        db, reviewer_id=principal.user_id, member_id=request.member_id
    ):
        raise _conflict_error()

    if not can_decide_request(db, principal, request):
        raise WorkflowError(
            status_code=403,
            code="not_assigned",
            detail="You can only decide a request assigned to you.",
        )

    procedures = list(request.procedures)
    by_id = {procedure.id: procedure for procedure in procedures}
    submitted_ids = {item.request_procedure_id for item in payload.decisions}
    issues: list[ValidationIssue] = []

    for item in payload.decisions:
        if item.request_procedure_id not in by_id:
            issues.append(
                ValidationIssue(
                    field="decisions",
                    code="unknown_procedure",
                    message="A decision references a procedure that is not on this request.",
                )
            )
    missing = set(by_id) - submitted_ids
    if missing:
        issues.append(
            ValidationIssue(
                field="decisions",
                code="missing_procedure",
                message="Submit a decision for every procedure on the request.",
            )
        )
    if issues:
        raise WorkflowError(
            status_code=422,
            code="decision_rejected",
            detail="The decision set is incomplete or invalid.",
            issues=issues,
        )

    decided_at = now or datetime.now(UTC)
    outcomes: list[DecisionOutcome] = []
    decision_details: list[dict[str, object]] = []
    for item in payload.decisions:
        procedure = by_id[item.request_procedure_id]
        decision = ProcedureDecision(
            request=request,
            request_procedure=procedure,
            outcome=item.outcome,
            decision_reason=item.decision_reason,
            internal_note=item.internal_note,
            decided_by_user_id=principal.user_id,
            decided_at=decided_at,
        )
        db.add(decision)
        outcomes.append(item.outcome)
        decision_details.append(
            {
                "request_procedure_id": str(procedure.id),
                "code_system": procedure.code_system.value,
                "code": procedure.code,
                "outcome": item.outcome.value,
                "decision_reason": item.decision_reason,
            }
        )

    if all(outcome == DecisionOutcome.APPROVED for outcome in outcomes):
        request.status = RequestStatus.APPROVED
    elif all(outcome == DecisionOutcome.DENIED for outcome in outcomes):
        request.status = RequestStatus.DENIED
    else:
        request.status = RequestStatus.PARTIALLY_APPROVED
    request.decided_at = decided_at

    active = request.active_assignment
    assigned_reviewer_id = active.reviewer_id if active is not None else None
    if active is not None:
        active.ended_at = decided_at
        active.end_reason = (
            AssignmentEndReason.DECIDED
            if principal.role == UserRole.REVIEWER
            and active.reviewer_id == principal.user_id
            else AssignmentEndReason.ADMIN_DECIDED
        )

    db.add(
        AuditEvent(
            request_id=request.id,
            actor_user_id=principal.user_id,
            action=AuditAction.REQUEST_DECIDED.value,
            details={
                "request_status": request.status.value,
                "actor_role": principal.role.value,
                "admin_override": principal.role == UserRole.ADMIN,
                "assigned_reviewer_id": str(assigned_reviewer_id)
                if assigned_reviewer_id
                else None,
                "decisions": decision_details,
            },
            correlation_id=get_correlation_id(),
        )
    )
    db.flush()
