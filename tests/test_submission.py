from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditEvent, Coverage, Member, Practice, User
from app.domain.enums import AuditAction, ProcedureCodeSystem, UserRole
from app.schemas.requests import RequestCreate
from app.services.submission import SubmissionRejected, submit_request
from tests.helpers import (
    link_member,
    make_coverage,
    make_member,
    make_plan,
    make_practice,
    make_user,
    principal_for,
)


@dataclass
class World:
    practice: Practice
    provider: User
    member: Member
    coverage: Coverage


@pytest.fixture
def world(db: Session) -> World:
    practice = make_practice(db)
    provider = make_user(
        db, role=UserRole.PROVIDER, subject="provider", practice=practice
    )
    member = make_member(db)
    link_member(db, member, practice)
    plan = make_plan(db)
    coverage = make_coverage(db, member=member, plan=plan)
    return World(practice, provider, member, coverage)


def payload_for(
    world: World, *, date_of_service: date = date(2026, 2, 1)
) -> RequestCreate:
    return RequestCreate(
        member_id=world.member.id,
        diagnosis_code="j45.909",
        date_of_service=date_of_service,
        procedures=[
            {
                "code_system": "cpt",
                "code": "99213",
                "units": 2,
                "description": "Office visit",
            },
            {"code_system": "hcpcs", "code": "J1100", "units": 1},
        ],
        clinical_note="  Patient has persistent asthma.  ",
    )


def test_submission_creates_request_coverage_and_audit(
    db: Session, world: World
) -> None:
    request = submit_request(
        db,
        principal_for(world.provider),
        payload_for(world),
        now=datetime(2026, 1, 15, 12, tzinfo=UTC),
        today=date(2026, 1, 1),
    )
    db.flush()

    assert request.request_number == "PA-2026-000001"
    assert request.status.value == "submitted"
    assert request.coverage_id == world.coverage.id
    assert request.diagnosis_code == "J45.909"
    assert {procedure.code for procedure in request.procedures} == {"99213", "J1100"}
    assert request.clinical_note is not None
    assert request.clinical_note.body == "Patient has persistent asthma."

    audit = db.scalar(select(AuditEvent))
    assert audit is not None
    assert audit.action == AuditAction.REQUEST_SUBMITTED.value
    assert audit.actor_user_id == world.provider.id
    assert audit.details["coverage_id"] == str(world.coverage.id)
    assert len(audit.details["procedures"]) == 2


def test_submission_accepts_the_last_day_of_the_window(
    db: Session, world: World
) -> None:
    today = date(2026, 1, 1)
    request = submit_request(
        db,
        principal_for(world.provider),
        payload_for(world, date_of_service=today + timedelta(days=365)),
        now=datetime(2026, 1, 15, 12, tzinfo=UTC),
        today=today,
    )
    assert request.date_of_service == today + timedelta(days=365)


def test_past_date_of_service_is_rejected(db: Session, world: World) -> None:
    with pytest.raises(SubmissionRejected) as exc_info:
        submit_request(
            db,
            principal_for(world.provider),
            payload_for(world, date_of_service=date(2025, 12, 31)),
            today=date(2026, 1, 1),
        )

    assert [issue.code for issue in exc_info.value.issues] == [
        "date_of_service_in_past"
    ]


def test_date_beyond_one_year_is_rejected(db: Session, world: World) -> None:
    today = date(2026, 1, 1)
    with pytest.raises(SubmissionRejected) as exc_info:
        submit_request(
            db,
            principal_for(world.provider),
            payload_for(world, date_of_service=today + timedelta(days=366)),
            today=today,
        )

    assert [issue.code for issue in exc_info.value.issues] == [
        "date_of_service_too_far_out"
    ]


def test_member_without_active_coverage_is_rejected(
    db: Session, world: World
) -> None:
    world.coverage.termination_date = date(2025, 12, 31)
    db.flush()

    with pytest.raises(SubmissionRejected) as exc_info:
        submit_request(
            db,
            principal_for(world.provider),
            payload_for(world),
            today=date(2026, 1, 1),
        )

    assert [issue.code for issue in exc_info.value.issues] == ["no_active_coverage"]


def test_member_not_linked_to_practice_is_rejected(
    db: Session, world: World
) -> None:
    other_practice = make_practice(db, code="P2", name="Other")
    other_provider = make_user(
        db, role=UserRole.PROVIDER, subject="other", practice=other_practice
    )

    with pytest.raises(SubmissionRejected) as exc_info:
        submit_request(
            db,
            principal_for(other_provider),
            payload_for(world),
            today=date(2026, 1, 1),
        )

    assert [issue.code for issue in exc_info.value.issues] == [
        "member_not_linked_to_practice"
    ]


def test_unknown_member_is_rejected(db: Session, world: World) -> None:
    payload = payload_for(world)
    payload.member_id = uuid4()

    with pytest.raises(SubmissionRejected) as exc_info:
        submit_request(
            db,
            principal_for(world.provider),
            payload,
            today=date(2026, 1, 1),
        )

    assert [issue.code for issue in exc_info.value.issues] == ["member_not_found"]


def test_rejection_collects_all_errors(db: Session, world: World) -> None:
    other_practice = make_practice(db, code="P2", name="Other")
    other_provider = make_user(
        db, role=UserRole.PROVIDER, subject="other", practice=other_practice
    )
    world.coverage.termination_date = date(2025, 12, 31)
    db.flush()

    with pytest.raises(SubmissionRejected) as exc_info:
        submit_request(
            db,
            principal_for(other_provider),
            payload_for(world, date_of_service=date(2025, 12, 1)),
            today=date(2026, 1, 1),
        )

    assert {issue.code for issue in exc_info.value.issues} == {
        "member_not_linked_to_practice",
        "date_of_service_in_past",
    }


def test_units_over_thirty_are_rejected_by_schema(world: World) -> None:
    with pytest.raises(ValidationError):
        RequestCreate(
            member_id=world.member.id,
            diagnosis_code="J45.909",
            date_of_service=date(2026, 2, 1),
            procedures=[{"code_system": "cpt", "code": "99213", "units": 31}],
        )


def test_duplicate_procedure_codes_are_rejected(world: World) -> None:
    with pytest.raises(ValidationError):
        RequestCreate(
            member_id=world.member.id,
            diagnosis_code="J45.909",
            date_of_service=date(2026, 2, 1),
            procedures=[
                {"code_system": "cpt", "code": "99213", "units": 1},
                {"code_system": "cpt", "code": "99213", "units": 2},
            ],
        )


@pytest.mark.parametrize(
    ("code_system", "code"),
    [
        (ProcedureCodeSystem.CPT, "9921"),
        (ProcedureCodeSystem.CPT, "ABCDE"),
        (ProcedureCodeSystem.HCPCS, "1100"),
        (ProcedureCodeSystem.HCPCS, "J11000"),
    ],
)
def test_procedure_code_formats_are_validated(
    world: World, code_system: ProcedureCodeSystem, code: str
) -> None:
    with pytest.raises(ValidationError):
        RequestCreate(
            member_id=world.member.id,
            diagnosis_code="J45.909",
            date_of_service=date(2026, 2, 1),
            procedures=[
                {"code_system": code_system.value, "code": code, "units": 1}
            ],
        )
