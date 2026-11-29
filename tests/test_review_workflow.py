import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AuditEvent,
    Coverage,
    Member,
    Practice,
    PriorAuthRequest,
    RequestAssignment,
    ReviewerPatientRelationship,
    User,
)
from app.domain.enums import (
    AssignmentEndReason,
    AuditAction,
    ClinicianType,
    DecisionOutcome,
    UserRole,
)
from app.schemas.requests import RequestCreate
from app.services.submission import submit_request
from tests.helpers import (
    auth_headers,
    link_member,
    make_coverage,
    make_member,
    make_plan,
    make_practice,
    make_reviewer,
    make_user,
    principal_for,
)

TODAY = date(2026, 1, 1)
SERVICE_DATE = date(2026, 2, 1)


@dataclass
class World:
    practice: Practice
    provider: User
    member: Member
    member_user: User
    reviewer: User
    other_reviewer: User
    conflicted_reviewer: User
    admin: User
    coverage: Coverage
    request: PriorAuthRequest


@pytest.fixture
def world(db: Session) -> World:
    practice = make_practice(db)
    provider = make_user(
        db, role=UserRole.PROVIDER, subject="provider", practice=practice
    )
    member_user = make_user(db, role=UserRole.MEMBER, subject="member")
    member = make_member(db, number="M1", user=member_user)
    link_member(db, member, practice)
    plan = make_plan(db)
    coverage = make_coverage(db, member=member, plan=plan)
    reviewer = make_reviewer(db, subject="reviewer")
    other_reviewer = make_reviewer(
        db, subject="other-reviewer", clinician_type=ClinicianType.PHYSICIAN
    )
    conflicted_reviewer = make_reviewer(db, subject="conflicted-reviewer")
    admin = make_user(db, role=UserRole.ADMIN, subject="admin")
    db.add(
        ReviewerPatientRelationship(
            reviewer_id=conflicted_reviewer.id, member_id=member.id
        )
    )
    db.flush()

    request = create_request(db, provider=provider, member=member)
    return World(
        practice,
        provider,
        member,
        member_user,
        reviewer,
        other_reviewer,
        conflicted_reviewer,
        admin,
        coverage,
        request,
    )


def create_request(
    db: Session,
    *,
    provider: User,
    member: Member,
    submitted_at: datetime = datetime(2026, 1, 1, 12, tzinfo=UTC),
    clinical_note: str = "Persistent asthma.",
) -> PriorAuthRequest:
    payload = RequestCreate(
        member_id=member.id,
        diagnosis_code="J45.909",
        date_of_service=SERVICE_DATE,
        procedures=[
            {"code_system": "cpt", "code": "99213", "units": 2},
            {"code_system": "hcpcs", "code": "J1100", "units": 1},
        ],
        clinical_note=clinical_note,
    )
    request = submit_request(
        db,
        principal_for(provider),
        payload,
        now=submitted_at,
        today=TODAY,
    )
    return request


def decision_payload(
    request: PriorAuthRequest,
    *,
    outcome: DecisionOutcome = DecisionOutcome.APPROVED,
    reason: str | None = None,
) -> dict[str, object]:
    return {
        "decisions": [
            {
                "request_procedure_id": str(procedure.id),
                "outcome": outcome.value,
                "decision_reason": reason,
                "internal_note": "Internal reviewer reasoning.",
            }
            for procedure in request.procedures
        ]
    }


def claim(api_client: TestClient, world: World, request_id: object) -> None:
    response = api_client.post(
        f"/v1/review/queue/{request_id}/claim",
        headers=auth_headers(world.reviewer),
    )
    assert response.status_code == 200, response.text


def test_queue_is_oldest_first_and_cursor_paginated(
    api_client: TestClient, world: World, db: Session
) -> None:
    create_request(
        db,
        provider=world.provider,
        member=world.member,
        submitted_at=datetime(2026, 1, 2, 12, tzinfo=UTC),
    )
    create_request(
        db,
        provider=world.provider,
        member=world.member,
        submitted_at=datetime(2026, 1, 3, 12, tzinfo=UTC),
    )

    first = api_client.get(
        "/v1/review/queue?limit=2", headers=auth_headers(world.reviewer)
    )
    assert first.status_code == 200
    body = first.json()
    assert [item["request_number"] for item in body["items"]] == [
        "PA-2026-000001",
        "PA-2026-000002",
    ]
    assert body["next_cursor"]

    second = api_client.get(
        f"/v1/review/queue?limit=2&cursor={body['next_cursor']}",
        headers=auth_headers(world.reviewer),
    )
    assert second.status_code == 200
    assert [item["request_number"] for item in second.json()["items"]] == [
        "PA-2026-000003"
    ]
    assert second.json()["next_cursor"] is None


def test_invalid_queue_cursor_is_rejected(
    api_client: TestClient, world: World
) -> None:
    response = api_client.get(
        "/v1/review/queue?cursor=not-a-cursor",
        headers=auth_headers(world.reviewer),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_cursor"


def test_queue_excludes_conflicted_reviewer(
    api_client: TestClient, world: World
) -> None:
    response = api_client.get(
        "/v1/review/queue", headers=auth_headers(world.conflicted_reviewer)
    )

    assert response.status_code == 200
    assert response.json()["items"] == []


def test_claim_assigns_request_and_audits(
    api_client: TestClient, world: World, db: Session
) -> None:
    claim(api_client, world, world.request.id)

    detail = api_client.get(
        f"/v1/review/requests/{world.request.id}",
        headers=auth_headers(world.reviewer),
    )
    assert detail.status_code == 200
    assert detail.json()["status"] == "in_review"
    assert detail.json()["clinical_note"] == "Persistent asthma."

    assignment = db.scalar(
        select(RequestAssignment).where(
            RequestAssignment.request_id == world.request.id,
            RequestAssignment.ended_at.is_(None),
        )
    )
    assert assignment is not None
    assert assignment.reviewer_id == world.reviewer.id

    audit = db.scalar(
        select(AuditEvent).where(
            AuditEvent.request_id == world.request.id,
            AuditEvent.action == AuditAction.REQUEST_CLAIMED.value,
        )
    )
    assert audit is not None
    assert audit.actor_user_id == world.reviewer.id


def test_claimed_request_leaves_queue(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)

    response = api_client.get(
        "/v1/review/queue", headers=auth_headers(world.reviewer)
    )
    assert response.status_code == 200
    assert response.json()["items"] == []


def test_request_cannot_be_claimed_twice(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)

    response = api_client.post(
        f"/v1/review/queue/{world.request.id}/claim",
        headers=auth_headers(world.other_reviewer),
    )

    assert response.status_code == 409
    assert response.json()["code"] == "request_not_claimable"


def test_conflicted_reviewer_cannot_claim(
    api_client: TestClient, world: World
) -> None:
    response = api_client.post(
        f"/v1/review/queue/{world.request.id}/claim",
        headers=auth_headers(world.conflicted_reviewer),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "reviewer_conflict"


def test_provider_cannot_claim(api_client: TestClient, world: World) -> None:
    response = api_client.post(
        f"/v1/review/queue/{world.request.id}/claim",
        headers=auth_headers(world.provider),
    )

    assert response.status_code == 403


def test_review_detail_is_scoped_to_assignment(
    api_client: TestClient, world: World
) -> None:
    before = api_client.get(
        f"/v1/review/requests/{world.request.id}",
        headers=auth_headers(world.reviewer),
    )
    assert before.status_code == 404

    claim(api_client, world, world.request.id)

    assigned = api_client.get(
        f"/v1/review/requests/{world.request.id}",
        headers=auth_headers(world.reviewer),
    )
    assert assigned.status_code == 200

    other = api_client.get(
        f"/v1/review/requests/{world.request.id}",
        headers=auth_headers(world.other_reviewer),
    )
    assert other.status_code == 404

    admin = api_client.get(
        f"/v1/review/requests/{world.request.id}",
        headers=auth_headers(world.admin),
    )
    assert admin.status_code == 200


def test_approval_closes_assignment_and_is_visible_to_member(
    api_client: TestClient, world: World, db: Session
) -> None:
    claim(api_client, world, world.request.id)

    response = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=decision_payload(world.request),
        headers=auth_headers(world.reviewer),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "decided"
    assert body["decided_by_user_id"] == str(world.reviewer.id)
    assert body["decided_at"] is not None
    assert all(
        item["decision"]["outcome"] == "approved" for item in body["procedures"]
    )
    assert all(
        item["decision"]["internal_note"] == "Internal reviewer reasoning."
        for item in body["procedures"]
    )

    assignment = db.scalar(
        select(RequestAssignment).where(
            RequestAssignment.request_id == world.request.id
        )
    )
    assert assignment is not None
    assert assignment.ended_at is not None
    assert assignment.end_reason == AssignmentEndReason.DECIDED

    audit = db.scalar(
        select(AuditEvent).where(
            AuditEvent.request_id == world.request.id,
            AuditEvent.action == AuditAction.REQUEST_DECIDED.value,
        )
    )
    assert audit is not None
    assert audit.details["admin_override"] is False
    assert len(audit.details["decisions"]) == 2

    member_detail = api_client.get(
        f"/v1/me/requests/{world.request.id}",
        headers=auth_headers(world.member_user),
    )
    assert member_detail.status_code == 200
    member_body = member_detail.json()
    assert member_body["status"] == "decided"
    assert member_body["clinical_note"] is None
    assert all(
        item["decision"]["outcome"] == "approved"
        for item in member_body["procedures"]
    )
    assert "internal_note" not in member_body["procedures"][0]["decision"]

    provider_detail = api_client.get(
        f"/v1/practice/requests/{world.request.id}",
        headers=auth_headers(world.provider),
    )
    assert provider_detail.status_code == 200
    assert "internal_note" not in provider_detail.json()["procedures"][0]["decision"]


def test_partial_approval_and_denial_reason_visible(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)
    procedures = world.request.procedures
    payload = {
        "decisions": [
            {
                "request_procedure_id": str(procedures[0].id),
                "outcome": "approved",
            },
            {
                "request_procedure_id": str(procedures[1].id),
                "outcome": "denied",
                "decision_reason": "Not covered by the plan.",
                "internal_note": "Benefit exclusion.",
            },
        ]
    }

    response = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=payload,
        headers=auth_headers(world.reviewer),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "decided"

    member_detail = api_client.get(
        f"/v1/me/requests/{world.request.id}",
        headers=auth_headers(world.member_user),
    )
    denied = next(
        item
        for item in member_detail.json()["procedures"]
        if item["decision"]["outcome"] == "denied"
    )
    assert denied["decision"]["decision_reason"] == "Not covered by the plan."
    assert "internal_note" not in denied["decision"]


def test_denial_requires_a_reason_at_schema_level(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)
    procedure = world.request.procedures[0]

    response = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json={
            "decisions": [
                {
                    "request_procedure_id": str(procedure.id),
                    "outcome": "denied",
                }
            ]
        },
        headers=auth_headers(world.reviewer),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_decision_must_cover_every_procedure(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)
    procedure = world.request.procedures[0]

    response = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json={
            "decisions": [
                {
                    "request_procedure_id": str(procedure.id),
                    "outcome": "approved",
                }
            ]
        },
        headers=auth_headers(world.reviewer),
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "decision_rejected"
    assert body["errors"][0]["code"] == "missing_procedure"


def test_decision_rejects_unknown_procedure(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)
    payload = decision_payload(world.request)
    payload["decisions"] = [
        *payload["decisions"],  # type: ignore[misc]
        {
            "request_procedure_id": str(uuid.uuid4()),
            "outcome": "approved",
        },
    ]

    response = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=payload,
        headers=auth_headers(world.reviewer),
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "decision_rejected"
    assert any(item["code"] == "unknown_procedure" for item in body["errors"])


def test_decision_rejects_duplicate_procedures(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)
    procedure = world.request.procedures[0]

    response = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json={
            "decisions": [
                {
                    "request_procedure_id": str(procedure.id),
                    "outcome": "approved",
                },
                {
                    "request_procedure_id": str(procedure.id),
                    "outcome": "denied",
                    "decision_reason": "Duplicate.",
                },
            ]
        },
        headers=auth_headers(world.reviewer),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_unassigned_reviewer_cannot_decide(
    api_client: TestClient, world: World
) -> None:
    response = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=decision_payload(world.request),
        headers=auth_headers(world.other_reviewer),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "not_assigned"


def test_final_decision_cannot_be_changed(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)
    first = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=decision_payload(world.request),
        headers=auth_headers(world.reviewer),
    )
    assert first.status_code == 200

    second = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=decision_payload(world.request, outcome=DecisionOutcome.DENIED, reason="x"),
        headers=auth_headers(world.reviewer),
    )
    assert second.status_code == 409
    assert second.json()["code"] == "request_final"


def test_admin_assigns_unclaimed_request(
    api_client: TestClient, world: World, db: Session
) -> None:
    response = api_client.post(
        f"/v1/admin/requests/{world.request.id}/assignment",
        json={"reviewer_id": str(world.reviewer.id)},
        headers=auth_headers(world.admin),
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "in_review"

    assignment = db.scalar(
        select(RequestAssignment).where(
            RequestAssignment.request_id == world.request.id,
            RequestAssignment.ended_at.is_(None),
        )
    )
    assert assignment is not None
    assert assignment.reviewer_id == world.reviewer.id

    audit = db.scalar(
        select(AuditEvent).where(
            AuditEvent.request_id == world.request.id,
            AuditEvent.action == AuditAction.REQUEST_ASSIGNED.value,
        )
    )
    assert audit is not None


def test_reassignment_requires_override_reason(
    api_client: TestClient, world: World, db: Session
) -> None:
    claim(api_client, world, world.request.id)

    missing_reason = api_client.post(
        f"/v1/admin/requests/{world.request.id}/assignment",
        json={"reviewer_id": str(world.other_reviewer.id)},
        headers=auth_headers(world.admin),
    )
    assert missing_reason.status_code == 422
    assert missing_reason.json()["errors"][0]["code"] == "override_reason_required"

    response = api_client.post(
        f"/v1/admin/requests/{world.request.id}/assignment",
        json={
            "reviewer_id": str(world.other_reviewer.id),
            "override_reason": "Original reviewer is on leave.",
        },
        headers=auth_headers(world.admin),
    )
    assert response.status_code == 200, response.text

    assignments = list(
        db.scalars(
            select(RequestAssignment)
            .where(RequestAssignment.request_id == world.request.id)
            .order_by(RequestAssignment.assigned_at)
        )
    )
    assert len(assignments) == 2
    assert assignments[0].ended_at is not None
    assert assignments[0].end_reason == AssignmentEndReason.REASSIGNED
    assert assignments[1].ended_at is None
    assert assignments[1].reviewer_id == world.other_reviewer.id

    audit = db.scalar(
        select(AuditEvent).where(
            AuditEvent.request_id == world.request.id,
            AuditEvent.action == AuditAction.REQUEST_REASSIGNED.value,
        )
    )
    assert audit is not None
    assert audit.details["override_reason"] == "Original reviewer is on leave."


def test_admin_cannot_reassign_to_the_same_reviewer(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)

    response = api_client.post(
        f"/v1/admin/requests/{world.request.id}/assignment",
        json={
            "reviewer_id": str(world.reviewer.id),
            "override_reason": "No change.",
        },
        headers=auth_headers(world.admin),
    )

    assert response.status_code == 409
    assert response.json()["code"] == "already_assigned"


def test_admin_cannot_assign_conflicted_reviewer(
    api_client: TestClient, world: World
) -> None:
    response = api_client.post(
        f"/v1/admin/requests/{world.request.id}/assignment",
        json={"reviewer_id": str(world.conflicted_reviewer.id)},
        headers=auth_headers(world.admin),
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["code"] == "reviewer_conflict"


def test_admin_cannot_assign_a_provider(
    api_client: TestClient, world: World
) -> None:
    response = api_client.post(
        f"/v1/admin/requests/{world.request.id}/assignment",
        json={"reviewer_id": str(world.provider.id)},
        headers=auth_headers(world.admin),
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["code"] == "reviewer_not_assignable"


def test_admin_can_decide_without_an_assignment(
    api_client: TestClient, world: World, db: Session
) -> None:
    response = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=decision_payload(world.request),
        headers=auth_headers(world.admin),
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "decided"

    audit = db.scalar(
        select(AuditEvent).where(
            AuditEvent.request_id == world.request.id,
            AuditEvent.action == AuditAction.REQUEST_DECIDED.value,
        )
    )
    assert audit is not None
    assert audit.details["admin_override"] is True
    assert audit.details["assigned_reviewer_id"] is None


def test_admin_decision_closes_active_assignment(
    api_client: TestClient, world: World, db: Session
) -> None:
    claim(api_client, world, world.request.id)

    response = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=decision_payload(world.request),
        headers=auth_headers(world.admin),
    )
    assert response.status_code == 200

    assignment = db.scalar(
        select(RequestAssignment).where(
            RequestAssignment.request_id == world.request.id
        )
    )
    assert assignment is not None
    assert assignment.end_reason == AssignmentEndReason.ADMIN_DECIDED


def test_admin_cannot_decide_when_conflicted(
    api_client: TestClient, world: World, db: Session
) -> None:
    db.add(
        ReviewerPatientRelationship(
            reviewer_id=world.admin.id, member_id=world.member.id
        )
    )
    db.flush()

    response = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=decision_payload(world.request),
        headers=auth_headers(world.admin),
    )

    assert response.status_code == 403
    assert response.json()["code"] == "reviewer_conflict"


def test_final_request_cannot_be_assigned(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)
    decided = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=decision_payload(world.request),
        headers=auth_headers(world.reviewer),
    )
    assert decided.status_code == 200

    response = api_client.post(
        f"/v1/admin/requests/{world.request.id}/assignment",
        json={"reviewer_id": str(world.other_reviewer.id)},
        headers=auth_headers(world.admin),
    )
    assert response.status_code == 409
    assert response.json()["code"] == "request_final"


def test_admin_list_and_detail_see_everything(
    api_client: TestClient, world: World
) -> None:
    listing = api_client.get(
        "/v1/admin/requests", headers=auth_headers(world.admin)
    )
    assert listing.status_code == 200
    assert len(listing.json()["items"]) == 1

    detail = api_client.get(
        f"/v1/admin/requests/{world.request.id}",
        headers=auth_headers(world.admin),
    )
    assert detail.status_code == 200
    assert detail.json()["clinical_note"] == "Persistent asthma."


def test_non_admin_cannot_use_admin_endpoints(
    api_client: TestClient, world: World
) -> None:
    listing = api_client.get(
        "/v1/admin/requests", headers=auth_headers(world.member_user)
    )
    assert listing.status_code == 403

    assignment = api_client.post(
        f"/v1/admin/requests/{world.request.id}/assignment",
        json={"reviewer_id": str(world.reviewer.id)},
        headers=auth_headers(world.reviewer),
    )
    assert assignment.status_code == 403


def test_request_decider_is_attributed(
    api_client: TestClient, world: World, db: Session
) -> None:
    db.refresh(world.request)
    assert world.request.decided_at is None
    assert world.request.decided_by_user_id is None

    claim(api_client, world, world.request.id)
    response = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=decision_payload(world.request),
        headers=auth_headers(world.reviewer),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "decided"
    assert body["decided_by_user_id"] == str(world.reviewer.id)
    assert body["decided_at"] is not None

    db.refresh(world.request)
    assert world.request.decided_by_user_id == world.reviewer.id
    assert world.request.decided_at is not None


def test_reviewer_loses_access_after_decision(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)
    decided = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=decision_payload(world.request),
        headers=auth_headers(world.reviewer),
    )
    assert decided.status_code == 200

    reviewer_view = api_client.get(
        f"/v1/review/requests/{world.request.id}",
        headers=auth_headers(world.reviewer),
    )
    assert reviewer_view.status_code == 404

    admin_view = api_client.get(
        f"/v1/review/requests/{world.request.id}",
        headers=auth_headers(world.admin),
    )
    assert admin_view.status_code == 200


def test_audit_trail_contains_workflow_events(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)
    decided = api_client.post(
        f"/v1/review/requests/{world.request.id}/decisions",
        json=decision_payload(world.request),
        headers=auth_headers(world.reviewer),
    )
    assert decided.status_code == 200

    response = api_client.get(
        f"/v1/admin/requests/{world.request.id}/audit",
        headers=auth_headers(world.admin),
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["action"] for item in items] == [
        "request.submitted",
        "request.claimed",
        "request.decided",
    ]
    assert all(item["actor"] is not None for item in items)
    assert items[-1]["actor"]["id"] == str(world.reviewer.id)
    assert items[-1]["actor"]["role"] == "reviewer"
    assert items[-1]["details"]["request_status"] == "decided"
    assert items[-1]["details"]["decided_by_user_id"] == str(world.reviewer.id)
    assert "Persistent asthma." not in response.text


def test_audit_trail_contains_reassignment(
    api_client: TestClient, world: World
) -> None:
    claim(api_client, world, world.request.id)
    reassigned = api_client.post(
        f"/v1/admin/requests/{world.request.id}/assignment",
        json={
            "reviewer_id": str(world.other_reviewer.id),
            "override_reason": "Original reviewer is on leave.",
        },
        headers=auth_headers(world.admin),
    )
    assert reassigned.status_code == 200

    response = api_client.get(
        f"/v1/admin/requests/{world.request.id}/audit",
        headers=auth_headers(world.admin),
    )
    assert response.status_code == 200
    items = response.json()["items"]
    reassignment = next(
        item for item in items if item["action"] == "request.reassigned"
    )
    assert reassignment["details"]["override_reason"] == (
        "Original reviewer is on leave."
    )
    assert reassignment["details"]["reviewer_id"] == str(world.other_reviewer.id)


def test_audit_trail_is_admin_only(
    api_client: TestClient, world: World
) -> None:
    for user in (world.member_user, world.provider, world.reviewer):
        response = api_client.get(
            f"/v1/admin/requests/{world.request.id}/audit",
            headers=auth_headers(user),
        )
        assert response.status_code == 403

    missing = api_client.get(
        f"/v1/admin/requests/{uuid.uuid4()}/audit",
        headers=auth_headers(world.admin),
    )
    assert missing.status_code == 404


def test_admin_can_lookup_request_by_number(
    api_client: TestClient, world: World
) -> None:
    response = api_client.get(
        f"/v1/admin/requests?request_number={world.request.request_number}",
        headers=auth_headers(world.admin),
    )
    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [
        str(world.request.id)
    ]

    missing = api_client.get(
        "/v1/admin/requests?request_number=PA-1999-999999",
        headers=auth_headers(world.admin),
    )
    assert missing.status_code == 200
    assert missing.json()["items"] == []


def test_submission_attempt_records_acceptance(
    api_client: TestClient, world: World
) -> None:
    response = api_client.post(
        "/v1/requests",
        json={
            "member_id": str(world.member.id),
            "diagnosis_code": "J45.909",
            "date_of_service": (date.today() + timedelta(days=30)).isoformat(),
            "procedures": [
                {"code_system": "cpt", "code": "99213", "units": 1}
            ],
            "clinical_note": "Accepted submission.",
        },
        headers=auth_headers(world.provider),
    )
    assert response.status_code == 201, response.text
    request = response.json()

    attempts = api_client.get(
        f"/v1/admin/submission-attempts?request_number={request['request_number']}",
        headers=auth_headers(world.admin),
    )
    assert attempts.status_code == 200
    items = attempts.json()["items"]
    assert len(items) == 1
    assert items[0]["outcome"] == "accepted"
    assert items[0]["request_id"] == request["id"]
    assert items[0]["request_number"] == request["request_number"]
    assert items[0]["clinical_note_present"] is True
    assert items[0]["errors"] is None


def test_submission_attempt_records_rejection_by_correlation_id(
    api_client: TestClient, world: World
) -> None:
    correlation_id = "support-rejection-1"
    response = api_client.post(
        "/v1/requests",
        json={
            "member_id": str(world.member.id),
            "diagnosis_code": "J45.909",
            "date_of_service": (date.today() - timedelta(days=1)).isoformat(),
            "procedures": [
                {"code_system": "cpt", "code": "99213", "units": 1}
            ],
            "clinical_note": "Rejected submission.",
        },
        headers={
            **auth_headers(world.provider),
            "X-Correlation-ID": correlation_id,
        },
    )
    assert response.status_code == 422
    assert response.headers["X-Correlation-ID"] == correlation_id

    attempts = api_client.get(
        f"/v1/admin/submission-attempts?correlation_id={correlation_id}",
        headers=auth_headers(world.admin),
    )
    assert attempts.status_code == 200
    items = attempts.json()["items"]
    assert len(items) == 1
    assert items[0]["outcome"] == "rejected"
    assert items[0]["correlation_id"] == correlation_id
    assert items[0]["request_id"] is None
    assert items[0]["clinical_note_present"] is True
    codes = {error["code"] for error in items[0]["errors"]}
    assert "date_of_service_in_past" in codes


def test_submission_attempts_are_admin_only(
    api_client: TestClient, world: World
) -> None:
    response = api_client.get(
        "/v1/admin/submission-attempts",
        headers=auth_headers(world.reviewer),
    )
    assert response.status_code == 403
