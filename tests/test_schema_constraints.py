from datetime import date
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import (
    Coverage,
    Member,
    Payer,
    Plan,
    Practice,
    PriorAuthRequest,
    ProcedureDecision,
    RequestAssignment,
    RequestedProcedure,
    User,
)
from app.domain.enums import DecisionOutcome, RequestStatus, UserRole
from app.main import app


def test_units_are_capped_at_thirty(db: Session) -> None:
    request = make_request(db)
    db.add(
        RequestedProcedure(
            request_id=request.id,
            code_system="cpt",
            code="99213",
            units=31,
        )
    )

    with pytest.raises(IntegrityError):
        db.flush()


def test_denial_requires_a_reason(db: Session) -> None:
    request = make_request(db)
    procedure = RequestedProcedure(
        request_id=request.id, code_system="cpt", code="99213", units=1
    )
    db.add(procedure)
    db.flush()
    db.add(
        ProcedureDecision(
            request_id=request.id,
            request_procedure_id=procedure.id,
            outcome=DecisionOutcome.DENIED,
            decided_by_user_id=request.submitted_by_user_id,
        )
    )

    with pytest.raises(IntegrityError):
        db.flush()


def test_only_one_active_assignment_per_request(db: Session) -> None:
    request = make_request(db)
    reviewer = add_user(db, role=UserRole.REVIEWER, subject="reviewer")
    db.add(
        RequestAssignment(
            request_id=request.id,
            reviewer_id=reviewer.id,
            assigned_by_user_id=request.submitted_by_user_id,
        )
    )
    db.flush()
    db.add(
        RequestAssignment(
            request_id=request.id,
            reviewer_id=reviewer.id,
            assigned_by_user_id=request.submitted_by_user_id,
        )
    )

    with pytest.raises(IntegrityError):
        db.flush()


def test_coverage_termination_cannot_precede_effective_date(db: Session) -> None:
    member = add_member(db)
    payer = Payer(code="P1", name="Payer")
    db.add(payer)
    db.flush()
    plan = Plan(payer_id=payer.id, code="GOLD", name="Gold")
    db.add(plan)
    db.flush()
    db.add(
        Coverage(
            member_id=member.id,
            plan_id=plan.id,
            effective_date=date(2026, 6, 1),
            termination_date=date(2026, 5, 1),
        )
    )

    with pytest.raises(IntegrityError):
        db.flush()


def test_dev_endpoints_are_hidden_in_production(api_client: TestClient) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(environment="production")

    response = api_client.get("/v1/dev/users")

    assert response.status_code == 404


def add_user(
    db: Session, *, role: UserRole, subject: str, practice_id: UUID | None = None
) -> User:
    user = User(
        identity_subject=subject,
        email=f"{subject}@example.test",
        display_name=subject,
        role=role,
        practice_id=practice_id,
    )
    db.add(user)
    db.flush()
    return user


def add_member(db: Session) -> Member:
    member = Member(
        member_number="M900",
        first_name="Test",
        last_name="Member",
        date_of_birth=date(1990, 1, 1),
    )
    db.add(member)
    db.flush()
    return member


def make_request(db: Session) -> PriorAuthRequest:
    practice = Practice(code="P900", name="Practice", timezone="America/New_York")
    db.add(practice)
    db.flush()
    provider = add_user(
        db, role=UserRole.PROVIDER, subject="provider", practice_id=practice.id
    )
    member = add_member(db)
    request = PriorAuthRequest(
        request_number="PA-2026-999999",
        member_id=member.id,
        practice_id=practice.id,
        submitted_by_user_id=provider.id,
        diagnosis_code="J45.909",
        date_of_service=date(2026, 12, 1),
        status=RequestStatus.SUBMITTED,
    )
    db.add(request)
    db.flush()
    return request
