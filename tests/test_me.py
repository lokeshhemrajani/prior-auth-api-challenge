from datetime import date
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.tokens import create_token
from app.config import get_settings
from app.db.models import Member, Practice, User
from app.domain.enums import UserRole


def make_user(
    db: Session,
    *,
    role: UserRole,
    subject: str = "dev-user",
    practice_id: UUID | None = None,
) -> User:
    user = User(
        identity_subject=subject,
        email=f"{subject}@example.test",
        display_name="Test User",
        role=role,
        practice_id=practice_id,
    )
    db.add(user)
    db.flush()
    return user


def token_for(user: User) -> str:
    settings = get_settings()
    return create_token(
        subject=user.identity_subject,
        role=user.role,
        secret=settings.auth_secret,
    )


def test_me_requires_a_token(api_client: TestClient) -> None:
    response = api_client.get("/v1/me")

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_returns_effective_permissions(
    api_client: TestClient, db: Session
) -> None:
    member_user = make_user(db, role=UserRole.MEMBER, subject="dev-member")
    member = Member(
        member_number="M100",
        first_name="Ava",
        last_name="Chen",
        date_of_birth=date(1985, 4, 12),
        user_id=member_user.id,
    )
    db.add(member)
    db.flush()

    response = api_client.get(
        "/v1/me", headers={"Authorization": f"Bearer {token_for(member_user)}"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "member"
    assert body["member_id"] == str(member.id)
    assert "requests:read:own" in body["permissions"]
    assert "requests:read:all" not in body["permissions"]


def test_database_role_wins_over_token_claim(
    api_client: TestClient, db: Session
) -> None:
    user = make_user(db, role=UserRole.ADMIN, subject="dev-promoted")
    stale_token = create_token(
        subject=user.identity_subject,
        role=UserRole.MEMBER,
        secret=get_settings().auth_secret,
    )

    response = api_client.get(
        "/v1/me", headers={"Authorization": f"Bearer {stale_token}"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "admin"
    assert "requests:read:all" in body["permissions"]


def test_inactive_user_is_rejected(api_client: TestClient, db: Session) -> None:
    user = make_user(db, role=UserRole.ADMIN, subject="dev-inactive")
    user.is_active = False
    db.flush()

    response = api_client.get(
        "/v1/me", headers={"Authorization": f"Bearer {token_for(user)}"}
    )

    assert response.status_code == 401


def test_dev_users_are_listed(api_client: TestClient, db: Session) -> None:
    make_user(db, role=UserRole.REVIEWER, subject="dev-reviewer")

    response = api_client.get("/v1/dev/users")

    assert response.status_code == 200
    assert any(item["identity_subject"] == "dev-reviewer" for item in response.json())


def test_dev_token_can_be_exchanged_for_me(
    api_client: TestClient, db: Session
) -> None:
    practice = Practice(code="P100", name="Test Practice", timezone="America/New_York")
    db.add(practice)
    db.flush()
    user = make_user(
        db,
        role=UserRole.PROVIDER,
        subject="dev-provider",
        practice_id=practice.id,
    )

    token_response = api_client.post("/v1/dev/tokens", json={"user_id": str(user.id)})
    assert token_response.status_code == 200
    token = token_response.json()["access_token"]

    me_response = api_client.get("/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert me_response.status_code == 200
    assert me_response.json()["practice_id"] == str(practice.id)
