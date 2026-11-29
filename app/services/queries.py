"""Read queries and response serialization helpers."""

import uuid
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, selectinload

from app.db.models import (
    Coverage,
    Plan,
    PriorAuthRequest,
    RequestedProcedure,
)
from app.schemas.requests import (
    CoverageView,
    DecisionView,
    InternalDecisionView,
    MemberView,
    PracticeView,
    ProcedureView,
    QueueItem,
    RequestDetail,
    RequestSummary,
    ReviewProcedureView,
    ReviewRequestDetail,
)


def _with_related(stmt: Select[Any]) -> Select[Any]:
    return stmt.options(
        selectinload(PriorAuthRequest.member),
        selectinload(PriorAuthRequest.practice),
        selectinload(PriorAuthRequest.clinical_note),
        selectinload(PriorAuthRequest.coverage)
        .selectinload(Coverage.plan)
        .selectinload(Plan.payer),
        selectinload(PriorAuthRequest.procedures).selectinload(
            RequestedProcedure.decision
        ),
    )


def list_requests(
    db: Session,
    *,
    member_id: uuid.UUID | None = None,
    practice_id: uuid.UUID | None = None,
    request_number: str | None = None,
    limit: int,
    offset: int,
) -> tuple[list[PriorAuthRequest], bool]:
    stmt = select(PriorAuthRequest)
    if member_id is not None:
        stmt = stmt.where(PriorAuthRequest.member_id == member_id)
    if practice_id is not None:
        stmt = stmt.where(PriorAuthRequest.practice_id == practice_id)
    if request_number is not None:
        stmt = stmt.where(PriorAuthRequest.request_number == request_number)

    stmt = _with_related(stmt).order_by(
        PriorAuthRequest.submitted_at.desc(), PriorAuthRequest.id.desc()
    )
    stmt = stmt.offset(offset).limit(limit + 1)
    rows = list(db.scalars(stmt))
    return rows[:limit], len(rows) > limit


def get_request(db: Session, request_id: uuid.UUID) -> PriorAuthRequest | None:
    return db.scalar(
        _with_related(select(PriorAuthRequest)).where(
            PriorAuthRequest.id == request_id
        )
    )


def procedure_view(procedure: RequestedProcedure) -> ProcedureView:
    decision = (
        DecisionView(
            outcome=procedure.decision.outcome,
            decision_reason=procedure.decision.decision_reason,
            decided_at=procedure.decision.decided_at,
        )
        if procedure.decision is not None
        else None
    )
    return ProcedureView(
        id=procedure.id,
        code_system=procedure.code_system,
        code=procedure.code,
        description=procedure.description,
        units=procedure.units,
        decision=decision,
    )


def request_summary(request: PriorAuthRequest) -> RequestSummary:
    return RequestSummary(
        id=request.id,
        request_number=request.request_number,
        status=request.status,
        diagnosis_code=request.diagnosis_code,
        date_of_service=request.date_of_service,
        submitted_at=request.submitted_at,
        member=MemberView(
            id=request.member.id,
            member_number=request.member.member_number,
            first_name=request.member.first_name,
            last_name=request.member.last_name,
        ),
        procedures=[
            procedure_view(procedure)
            for procedure in sorted(request.procedures, key=lambda item: item.code)
        ],
    )


def request_detail(
    request: PriorAuthRequest, *, include_clinical_note: bool
) -> RequestDetail:
    summary = request_summary(request)
    coverage = None
    if request.coverage is not None:
        coverage = CoverageView(
            plan_name=request.coverage.plan.name,
            payer_name=request.coverage.plan.payer.name,
            effective_date=request.coverage.effective_date,
            termination_date=request.coverage.termination_date,
        )

    note = request.clinical_note
    return RequestDetail(
        **summary.model_dump(),
        practice=PracticeView(
            id=request.practice.id,
            name=request.practice.name,
            timezone=request.practice.timezone,
        ),
        coverage=coverage,
        clinical_note=note.body if include_clinical_note and note is not None else None,
    )


def queue_item(request: PriorAuthRequest) -> QueueItem:
    return QueueItem(
        id=request.id,
        request_number=request.request_number,
        submitted_at=request.submitted_at,
        date_of_service=request.date_of_service,
        diagnosis_code=request.diagnosis_code,
        member=MemberView(
            id=request.member.id,
            member_number=request.member.member_number,
            first_name=request.member.first_name,
            last_name=request.member.last_name,
        ),
        practice=PracticeView(
            id=request.practice.id,
            name=request.practice.name,
            timezone=request.practice.timezone,
        ),
        procedures=[
            procedure_view(procedure)
            for procedure in sorted(request.procedures, key=lambda item: item.code)
        ],
    )


def review_procedure_view(procedure: RequestedProcedure) -> ReviewProcedureView:
    decision = None
    if procedure.decision is not None:
        decision = InternalDecisionView(
            outcome=procedure.decision.outcome,
            decision_reason=procedure.decision.decision_reason,
            internal_note=procedure.decision.internal_note,
            decided_by_user_id=procedure.decision.decided_by_user_id,
            decided_at=procedure.decision.decided_at,
        )
    return ReviewProcedureView(
        id=procedure.id,
        code_system=procedure.code_system,
        code=procedure.code,
        description=procedure.description,
        units=procedure.units,
        decision=decision,
    )


def review_request_detail(
    request: PriorAuthRequest, *, include_clinical_note: bool = True
) -> ReviewRequestDetail:
    coverage = None
    if request.coverage is not None:
        coverage = CoverageView(
            plan_name=request.coverage.plan.name,
            payer_name=request.coverage.plan.payer.name,
            effective_date=request.coverage.effective_date,
            termination_date=request.coverage.termination_date,
        )

    note = request.clinical_note
    return ReviewRequestDetail(
        id=request.id,
        request_number=request.request_number,
        status=request.status,
        diagnosis_code=request.diagnosis_code,
        date_of_service=request.date_of_service,
        submitted_at=request.submitted_at,
        decided_at=request.decided_at,
        decided_by_user_id=request.decided_by_user_id,
        member=MemberView(
            id=request.member.id,
            member_number=request.member.member_number,
            first_name=request.member.first_name,
            last_name=request.member.last_name,
        ),
        practice=PracticeView(
            id=request.practice.id,
            name=request.practice.name,
            timezone=request.practice.timezone,
        ),
        coverage=coverage,
        procedures=[
            review_procedure_view(procedure)
            for procedure in sorted(request.procedures, key=lambda item: item.code)
        ],
        clinical_note=note.body if include_clinical_note and note is not None else None,
    )
