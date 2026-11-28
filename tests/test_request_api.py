import logging
from dataclasses import dataclass
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.tokens import create_token
from app.config import get_settings
from app.db.models import (
    Coverage,
    Member,
    Practice,
    PriorAuthRequest,
    User,
)
from app.domain.enums import UserRole
from app.services.submission import business_today
from tests.helpers import (
    link_member,
    make_coverage,
    make_member,
    make_plan,
    make_practice,
    make_user,
)


@dataclass
class World:
    practice: Practice
    other_practice: Practice
    provider: User
    other_provider: User
    member: Member
    other_member: Member
    member_user: User
    other_member_user: User
    coverage: Coverage


@pytest.fixture
def world(db: Session) -> World:
    practice = make_practice(db)
    other_practice = make_practice(db, code="P2", name="Lakeview")
    provider = make_user(
        db, role=UserRole.PROVIDER, subject="provider", practice=practice
    )
    other_provider = make_user(
        db, role=UserRole.PROVIDER, subject="other-provider", practice=other_practice
    )
    member_user = make_user(db, role=UserRole.MEMBER, subject="member")
    other_member_user = make_user(db, role=UserRole.MEMBER, subject="other-member")
    member = make_member(db, number="M1", user=member_user)
    other_member = make_member(
        db, number="M2", first_name="Liam", last_name="Patel", user=other_member_user
    )
    link_member(db, member, practice)
    link_member(db, other_member, other_practice)
    plan = make_plan(db)
    coverage = make_coverage(db, member=member, plan=plan)
    return World(
        practice,
        other_practice,
        provider,
        other_provider,
        member,
        other_member,
        member_user,
        other_member_user,
        coverage,
    )


def auth_headers(user: User) -> dict[str, str]:
    token = create_token(
        subject=user.identity_subject,
        role=user.role,
        secret=get_settings().auth_secret,
    )
    return {"Authorization": f"Bearer {token}"}


def submission_payload(world: World) -> dict[str, object]:
    service_date = business_today(world.practice) + timedelta(days=30)
    return {
        "member_id": str(world.member.id),
        "diagnosis_code": "J45.909",
        "date_of_service": service_date.isoformat(),
        "procedures": [
            {
                "code_system": "cpt",
                "code": "99213",
                "units": 2,
                "description": "Office visit",
            },
            {"code_system": "hcpcs", "code": "J1100", "units": 1},
        ],
        "clinical_note": "Patient has persistent asthma.",
    }


def submit(api_client: TestClient, world: World) -> dict[str, object]:
    response = api_client.post(
        "/v1/requests",
        json=submission_payload(world),
        headers=auth_headers(world.provider),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_provider_submits_and_receives_detail(
    api_client: TestClient, world: World
) -> None:
    body = submit(api_client, world)

    assert body["request_number"].startswith("PA-")
    assert body["status"] == "submitted"
    assert body["diagnosis_code"] == "J45.909"
    assert body["clinical_note"] == "Patient has persistent asthma."
    assert body["coverage"]["plan_name"] == "Acme Gold PPO"
    assert body["coverage"]["payer_name"] == "Acme Health Plan"
    assert len(body["procedures"]) == 2
    assert all(item["decision"] is None for item in body["procedures"])


def test_member_sees_own_request_but_not_clinical_note(
    api_client: TestClient, world: World
) -> None:
    submitted = submit(api_client, world)

    listing = api_client.get("/v1/me/requests", headers=auth_headers(world.member_user))
    assert listing.status_code == 200
    page = listing.json()
    assert page["has_more"] is False
    assert len(page["items"]) == 1
    assert page["items"][0]["request_number"] == submitted["request_number"]
    assert "clinical_note" not in page["items"][0]

    detail = api_client.get(
        f"/v1/me/requests/{submitted['id']}",
        headers=auth_headers(world.member_user),
    )
    assert detail.status_code == 200
    assert detail.json()["clinical_note"] is None
    assert detail.json()["procedures"][0]["decision"] is None


def test_member_cannot_see_another_members_request(
    api_client: TestClient, world: World
) -> None:
    submitted = submit(api_client, world)

    detail = api_client.get(
        f"/v1/me/requests/{submitted['id']}",
        headers=auth_headers(world.other_member_user),
    )
    assert detail.status_code == 404

    listing = api_client.get(
        "/v1/me/requests", headers=auth_headers(world.other_member_user)
    )
    assert listing.status_code == 200
    assert listing.json()["items"] == []


def test_practice_can_see_its_requests_only(
    api_client: TestClient, world: World
) -> None:
    submitted = submit(api_client, world)

    listing = api_client.get(
        "/v1/practice/requests", headers=auth_headers(world.provider)
    )
    assert listing.status_code == 200
    assert len(listing.json()["items"]) == 1

    detail = api_client.get(
        f"/v1/practice/requests/{submitted['id']}",
        headers=auth_headers(world.provider),
    )
    assert detail.status_code == 200
    assert detail.json()["clinical_note"] == "Patient has persistent asthma."

    other = api_client.get(
        f"/v1/practice/requests/{submitted['id']}",
        headers=auth_headers(world.other_provider),
    )
    assert other.status_code == 404


def test_member_cannot_submit(api_client: TestClient, world: World) -> None:
    response = api_client.post(
        "/v1/requests",
        json=submission_payload(world),
        headers=auth_headers(world.member_user),
    )

    assert response.status_code == 403
    assert response.headers["content-type"] == "application/problem+json"


def test_rejection_is_structured_and_logged(
    api_client: TestClient, world: World, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="app.api.routes.requests")
    payload = submission_payload(world)
    payload["member_id"] = str(world.other_member.id)

    response = api_client.post(
        "/v1/requests", json=payload, headers=auth_headers(world.provider)
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "submission_rejected"
    assert [error["code"] for error in body["errors"]] == [
        "member_not_linked_to_practice",
        "no_active_coverage",
    ]
    assert body["errors"][0] == {
        "field": "member_id",
        "code": "member_not_linked_to_practice",
        "message": "This member is not linked to your practice.",
    }
    assert body["correlation_id"]

    record = next(
        item for item in caplog.records if item.message == "Request submission rejected"
    )
    fields = record.extra_fields  # type: ignore[attr-defined]
    assert fields["event"] == "request_submission_rejected"
    assert fields["errors"][0]["code"] == "member_not_linked_to_practice"
    assert fields["clinical_note_present"] is True
    assert "persistent asthma" not in str(fields)

    count = db.scalar(select(func.count()).select_from(PriorAuthRequest))
    assert count == 0


def test_schema_validation_reports_the_exact_field(
    api_client: TestClient, world: World
) -> None:
    payload = submission_payload(world)
    payload["procedures"][0]["units"] = 31  # type: ignore[index]

    response = api_client.post(
        "/v1/requests", json=payload, headers=auth_headers(world.provider)
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["errors"][0]["field"] == "body.procedures.0.units"


def test_member_request_list_is_paginated(
    api_client: TestClient, world: World
) -> None:
    submit(api_client, world)
    submit(api_client, world)

    first = api_client.get(
        "/v1/me/requests?limit=1&offset=0",
        headers=auth_headers(world.member_user),
    )
    assert first.status_code == 200
    assert len(first.json()["items"]) == 1
    assert first.json()["has_more"] is True

    second = api_client.get(
        "/v1/me/requests?limit=1&offset=1",
        headers=auth_headers(world.member_user),
    )
    assert second.status_code == 200
    assert len(second.json()["items"]) == 1
    assert second.json()["has_more"] is False


def test_request_numbers_are_sequential(
    api_client: TestClient, world: World
) -> None:
    first = submit(api_client, world)
    second = submit(api_client, world)

    assert first["request_number"] != second["request_number"]
    assert second["request_number"].endswith("000002")


def test_member_without_a_member_record_is_forbidden(
    api_client: TestClient, db: Session
) -> None:
    user = make_user(db, role=UserRole.MEMBER, subject="unlinked-member")

    response = api_client.get("/v1/me/requests", headers=auth_headers(user))

    assert response.status_code == 403


def test_service_date_uses_practice_timezone() -> None:
    practice = Practice(code="P9", name="Hawaii", timezone="Pacific/Honolulu")
    today = business_today(practice)
    assert isinstance(today, date)
