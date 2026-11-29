import uuid
from dataclasses import dataclass
from datetime import date, datetime

import pytest
from sqlalchemy.orm import Session

from app.auth.dependencies import Principal
from app.auth.permissions import permissions_for
from app.db.models import (
    Member,
    PatientPracticeLink,
    Practice,
    PriorAuthRequest,
    RequestAssignment,
    ReviewerPatientRelationship,
    User,
)
from app.domain.enums import AssignmentEndReason, RequestStatus, UserRole
from app.policies.requests import (
    can_assign_reviewer,
    can_claim_request,
    can_decide_request,
    can_read_request,
    can_submit_for_member,
    is_reviewer_conflicted,
)


def principal_for(
    user: User,
    *,
    member_id: uuid.UUID | None = None,
) -> Principal:
    return Principal(
        user_id=user.id,
        identity_subject=user.identity_subject,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        practice_id=user.practice_id,
        member_id=member_id,
        permissions=permissions_for(user.role),
    )


def add_user(
    db: Session,
    *,
    role: UserRole,
    subject: str,
    practice: Practice | None = None,
) -> User:
    user = User(
        identity_subject=subject,
        email=f"{subject}@example.test",
        display_name=subject,
        role=role,
        practice_id=practice.id if practice else None,
    )
    db.add(user)
    db.flush()
    return user


@dataclass
class World:
    practice: Practice
    member: Member
    provider: User
    member_user: User
    reviewer: User
    admin: User
    request: PriorAuthRequest


@pytest.fixture
def world(db: Session) -> World:
    practice = Practice(code="P1", name="Pine Street", timezone="America/New_York")
    db.add(practice)
    db.flush()

    provider = add_user(db, role=UserRole.PROVIDER, subject="provider", practice=practice)
    member_user = add_user(db, role=UserRole.MEMBER, subject="member")
    reviewer = add_user(db, role=UserRole.REVIEWER, subject="reviewer")
    admin = add_user(db, role=UserRole.ADMIN, subject="admin")

    member = Member(
        member_number="M1",
        first_name="Ava",
        last_name="Chen",
        date_of_birth=date(1985, 4, 12),
        user_id=member_user.id,
    )
    db.add(member)
    db.flush()
    db.add(PatientPracticeLink(member_id=member.id, practice_id=practice.id))

    request = PriorAuthRequest(
        request_number="PA-2026-000001",
        member_id=member.id,
        practice_id=practice.id,
        submitted_by_user_id=provider.id,
        diagnosis_code="J45.909",
        date_of_service=date(2026, 12, 1),
        status=RequestStatus.SUBMITTED,
    )
    db.add(request)
    db.flush()
    return World(practice, member, provider, member_user, reviewer, admin, request)


def test_admin_and_member_and_practice_can_read(world: World) -> None:
    assert can_read_request(principal_for(world.admin), world.request)
    assert can_read_request(
        principal_for(world.member_user, member_id=world.member.id), world.request
    )
    assert can_read_request(principal_for(world.provider), world.request)


def test_unrelated_member_and_provider_cannot_read(db: Session, world: World) -> None:
    other_member = add_user(db, role=UserRole.MEMBER, subject="other-member")
    other_practice = Practice(code="P2", name="Other", timezone="America/Chicago")
    db.add(other_practice)
    db.flush()
    other_provider = add_user(
        db, role=UserRole.PROVIDER, subject="other-provider", practice=other_practice
    )

    assert not can_read_request(principal_for(other_member), world.request)
    assert not can_read_request(principal_for(other_provider), world.request)


def test_reviewer_can_read_only_assigned_requests(db: Session, world: World) -> None:
    reviewer = principal_for(world.reviewer)
    assert not can_read_request(reviewer, world.request)

    db.add(
        RequestAssignment(
            request_id=world.request.id,
            reviewer_id=world.reviewer.id,
            assigned_by_user_id=world.admin.id,
        )
    )
    db.flush()
    db.refresh(world.request)

    assert can_read_request(reviewer, world.request)


def test_conflict_of_interest_blocks_claim(db: Session, world: World) -> None:
    reviewer = principal_for(world.reviewer)
    assert can_claim_request(db, reviewer, world.request)

    db.add(
        ReviewerPatientRelationship(
            reviewer_id=world.reviewer.id, member_id=world.member.id
        )
    )
    db.flush()

    assert is_reviewer_conflicted(
        db, reviewer_id=world.reviewer.id, member_id=world.member.id
    )
    assert not can_claim_request(db, reviewer, world.request)


def test_assigned_reviewer_can_decide(db: Session, world: World) -> None:
    reviewer = principal_for(world.reviewer)
    assert not can_decide_request(db, reviewer, world.request)

    assignment = RequestAssignment(
        request_id=world.request.id,
        reviewer_id=world.reviewer.id,
        assigned_by_user_id=world.admin.id,
    )
    db.add(assignment)
    db.flush()
    db.refresh(world.request)

    assert can_decide_request(db, reviewer, world.request)
    assert can_decide_request(db, principal_for(world.admin), world.request)

    assignment.ended_at = datetime.now().astimezone()
    assignment.end_reason = AssignmentEndReason.DECIDED
    db.flush()
    db.refresh(world.request)

    assert not can_decide_request(db, reviewer, world.request)


def test_final_request_cannot_be_decided(db: Session, world: World) -> None:
    world.request.status = RequestStatus.DECIDED
    assert not can_decide_request(db, principal_for(world.admin), world.request)


def test_conflicted_admin_cannot_decide(db: Session, world: World) -> None:
    db.add(
        ReviewerPatientRelationship(
            reviewer_id=world.admin.id, member_id=world.member.id
        )
    )
    db.flush()

    assert not can_decide_request(db, principal_for(world.admin), world.request)


def test_admin_can_assign_reviewer_but_not_conflicted_one(
    db: Session, world: World
) -> None:
    admin = principal_for(world.admin)
    assert can_assign_reviewer(db, admin, world.request, world.reviewer)

    db.add(
        ReviewerPatientRelationship(
            reviewer_id=world.reviewer.id, member_id=world.member.id
        )
    )
    db.flush()
    assert not can_assign_reviewer(db, admin, world.request, world.reviewer)


def test_admin_cannot_assign_non_reviewer_or_submitter(
    db: Session, world: World
) -> None:
    assert not can_assign_reviewer(
        db, principal_for(world.admin), world.request, world.provider
    )
    assert not can_assign_reviewer(db, principal_for(world.admin), world.request, world.admin)


def test_provider_link_controls_submission(db: Session, world: World) -> None:
    provider = principal_for(world.provider)
    assert can_submit_for_member(db, provider, member_id=world.member.id)

    unlinked = Member(
        member_number="M2",
        first_name="Liam",
        last_name="Patel",
        date_of_birth=date(1979, 9, 3),
    )
    db.add(unlinked)
    db.flush()
    assert not can_submit_for_member(db, provider, member_id=unlinked.id)
