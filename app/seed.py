"""Seed synthetic identity, coverage, and reviewer-conflict data.

The script is idempotent: every row has a deterministic UUID derived from a
stable key, so running it repeatedly updates the same records.

    python -m app.seed
"""

import uuid
from datetime import date
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.tokens import create_token
from app.config import get_settings
from app.db.base import Base
from app.db.models import (
    Coverage,
    Member,
    PatientPracticeLink,
    Payer,
    Plan,
    Practice,
    ReviewerPatientRelationship,
    ReviewerProfile,
    User,
)
from app.db.session import SessionLocal
from app.domain.enums import ClinicianType, UserRole

NAMESPACE = uuid.UUID("b7f1d4b2-0c2a-4a6e-9a6d-0e9b1e6f4a10")


def seed_id(key: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, key)


def upsert(db: Session, model: type[Base], object_id: uuid.UUID, **values: Any) -> Any:
    instance = db.get(model, object_id)
    if instance is None:
        instance = cast(Any, model)(id=object_id, **values)
        db.add(instance)
    else:
        for key, value in values.items():
            setattr(instance, key, value)
    return instance


PRACTICES = [
    ("practice.pine", "PINE", "Pine Street Family Medicine", "America/New_York"),
    ("practice.lakeview", "LAKE", "Lakeview Health Partners", "America/Chicago"),
    ("practice.pacific", "PACIFIC", "Pacific Coast Medical Group", "America/Los_Angeles"),
    ("practice.aloha", "ALOHA", "Aloha Community Clinic", "Pacific/Honolulu"),
]

PAYERS = [
    ("payer.acme", "ACME", "Acme Health Plan"),
    ("payer.blue", "BLUE", "Blue Horizon Health"),
]

PLANS = [
    ("plan.acme.gold", "payer.acme", "ACME-GOLD", "Acme Gold PPO"),
    ("plan.acme.silver", "payer.acme", "ACME-SILVER", "Acme Silver HMO"),
    ("plan.blue.select", "payer.blue", "BLUE-SELECT", "Blue Horizon Select"),
]

USERS = [
    ("user.admin", "dev-admin", "admin@prior-auth.local", "Ops Admin", UserRole.ADMIN, None),
    (
        "user.reviewer.nurse",
        "dev-reviewer-nurse",
        "nurse@prior-auth.local",
        "Nora Nurse",
        UserRole.REVIEWER,
        None,
    ),
    (
        "user.reviewer.physician",
        "dev-reviewer-physician",
        "physician@prior-auth.local",
        "Dr. Priya Rao",
        UserRole.REVIEWER,
        None,
    ),
    (
        "user.reviewer.conflicted",
        "dev-reviewer-conflicted",
        "conflicted@prior-auth.local",
        "Dr. Connor Conflict",
        UserRole.REVIEWER,
        None,
    ),
    (
        "user.provider.pine",
        "dev-provider-pine",
        "pine@prior-auth.local",
        "Pat Pine",
        UserRole.PROVIDER,
        "practice.pine",
    ),
    (
        "user.provider.lakeview",
        "dev-provider-lakeview",
        "lakeview@prior-auth.local",
        "Lee Lake",
        UserRole.PROVIDER,
        "practice.lakeview",
    ),
    (
        "user.provider.pacific",
        "dev-provider-pacific",
        "pacific@prior-auth.local",
        "Paula Pacific",
        UserRole.PROVIDER,
        "practice.pacific",
    ),
    (
        "user.member.ava",
        "dev-member-ava",
        "ava@prior-auth.local",
        "Ava Chen",
        UserRole.MEMBER,
        None,
    ),
    (
        "user.member.liam",
        "dev-member-liam",
        "liam@prior-auth.local",
        "Liam Patel",
        UserRole.MEMBER,
        None,
    ),
]

MEMBERS = [
    ("member.ava", "M000001", "Ava", "Chen", date(1985, 4, 12), "user.member.ava"),
    ("member.liam", "M000002", "Liam", "Patel", date(1979, 9, 3), "user.member.liam"),
    ("member.sofia", "M000003", "Sofia", "Reyes", date(1992, 1, 27), None),
    ("member.noah", "M000004", "Noah", "Williams", date(1968, 6, 15), None),
]

LINKS = [
    ("member.ava", "practice.pine"),
    ("member.liam", "practice.lakeview"),
    ("member.sofia", "practice.pacific"),
    ("member.noah", "practice.aloha"),
]

COVERAGES = [
    ("coverage.ava", "member.ava", "plan.acme.gold", date(2025, 1, 1), None),
    ("coverage.liam", "member.liam", "plan.blue.select", date(2025, 1, 1), None),
    ("coverage.sofia", "member.sofia", "plan.acme.silver", date(2023, 1, 1), date(2026, 6, 30)),
    ("coverage.noah", "member.noah", "plan.blue.select", date(2026, 1, 1), None),
]

REVIEWER_PROFILES = [
    ("user.reviewer.nurse", ClinicianType.NURSE, "RN-1001"),
    ("user.reviewer.physician", ClinicianType.PHYSICIAN, "MD-2002"),
    ("user.reviewer.conflicted", ClinicianType.PHYSICIAN, "MD-2003"),
]

CONFLICTS = [
    ("user.reviewer.conflicted", "member.ava"),
]


def seed(db: Session) -> list[User]:
    for key, code, name, timezone in PRACTICES:
        upsert(db, Practice, seed_id(key), code=code, name=name, timezone=timezone)

    for key, code, name in PAYERS:
        upsert(db, Payer, seed_id(key), code=code, name=name)

    for key, payer_key, code, name in PLANS:
        upsert(db, Plan, seed_id(key), payer_id=seed_id(payer_key), code=code, name=name)

    for key, subject, email, display_name, role, practice_key in USERS:
        upsert(
            db,
            User,
            seed_id(key),
            identity_subject=subject,
            email=email,
            display_name=display_name,
            role=role,
            practice_id=seed_id(practice_key) if practice_key else None,
            is_active=True,
        )

    for key, number, first, last, dob, user_key in MEMBERS:
        upsert(
            db,
            Member,
            seed_id(key),
            member_number=number,
            first_name=first,
            last_name=last,
            date_of_birth=dob,
            user_id=seed_id(user_key) if user_key else None,
        )

    for member_key, practice_key in LINKS:
        if db.get(PatientPracticeLink, (seed_id(member_key), seed_id(practice_key))) is None:
            db.add(
                PatientPracticeLink(
                    member_id=seed_id(member_key), practice_id=seed_id(practice_key)
                )
            )

    for key, member_key, plan_key, effective, termination in COVERAGES:
        upsert(
            db,
            Coverage,
            seed_id(key),
            member_id=seed_id(member_key),
            plan_id=seed_id(plan_key),
            effective_date=effective,
            termination_date=termination,
        )

    for key, clinician_type, license_number in REVIEWER_PROFILES:
        profile = db.get(ReviewerProfile, seed_id(key))
        if profile is None:
            db.add(
                ReviewerProfile(
                    user_id=seed_id(key),
                    clinician_type=clinician_type,
                    license_number=license_number,
                )
            )
        else:
            profile.clinician_type = clinician_type
            profile.license_number = license_number

    for reviewer_key, member_key in CONFLICTS:
        if (
            db.get(ReviewerPatientRelationship, (seed_id(reviewer_key), seed_id(member_key)))
            is None
        ):
            db.add(
                ReviewerPatientRelationship(
                    reviewer_id=seed_id(reviewer_key), member_id=seed_id(member_key)
                )
            )

    db.flush()
    return list(
        db.scalars(
            select(User).where(User.id.in_([seed_id(key) for key, *_ in USERS]))
            .order_by(User.role, User.email)
        )
    )


def main() -> None:
    settings = get_settings()
    with SessionLocal() as db:
        users = seed(db)
        db.commit()

        print(f"Seeded {len(users)} users and synthetic coverage data.")
        print("")
        print(f"{'ROLE':10} {'EMAIL':32} {'IDENTITY SUBJECT':28} USER ID")
        for user in users:
            print(
                f"{user.role:10} {user.email:32} "
                f"{user.identity_subject:28} {user.id}"
            )

        if settings.dev_endpoints_enabled:
            print("")
            print("Development bearer tokens:")
            for user in users:
                token = create_token(
                    subject=user.identity_subject,
                    role=user.role,
                    secret=settings.auth_secret,
                    ttl_seconds=settings.auth_token_ttl_seconds,
                )
                print(f"{user.email}: {token}")


if __name__ == "__main__":
    main()
