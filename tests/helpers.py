import uuid
from datetime import date

from sqlalchemy.orm import Session

from app.auth.dependencies import Principal
from app.auth.permissions import permissions_for
from app.auth.tokens import create_token
from app.config import get_settings
from app.db.models import (
    Coverage,
    Member,
    PatientPracticeLink,
    Payer,
    Plan,
    Practice,
    ReviewerProfile,
    User,
)
from app.domain.enums import ClinicianType, UserRole


def make_practice(
    db: Session,
    *,
    code: str = "P1",
    name: str = "Pine Street Family Medicine",
    timezone: str = "America/New_York",
) -> Practice:
    practice = Practice(code=code, name=name, timezone=timezone)
    db.add(practice)
    db.flush()
    return practice


def make_user(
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


def make_member(
    db: Session,
    *,
    number: str = "M1",
    first_name: str = "Ava",
    last_name: str = "Chen",
    user: User | None = None,
) -> Member:
    member = Member(
        member_number=number,
        first_name=first_name,
        last_name=last_name,
        date_of_birth=date(1985, 4, 12),
        user_id=user.id if user else None,
    )
    db.add(member)
    db.flush()
    return member


def link_member(db: Session, member: Member, practice: Practice) -> None:
    db.add(PatientPracticeLink(member_id=member.id, practice_id=practice.id))
    db.flush()


def make_plan(
    db: Session,
    *,
    payer_code: str = "ACME",
    plan_code: str = "GOLD",
    payer_name: str = "Acme Health Plan",
    plan_name: str = "Acme Gold PPO",
) -> Plan:
    payer = Payer(code=payer_code, name=payer_name)
    db.add(payer)
    db.flush()
    plan = Plan(payer_id=payer.id, code=plan_code, name=plan_name)
    db.add(plan)
    db.flush()
    return plan


def make_coverage(
    db: Session,
    *,
    member: Member,
    plan: Plan,
    effective_date: date = date(2020, 1, 1),
    termination_date: date | None = None,
) -> Coverage:
    coverage = Coverage(
        member_id=member.id,
        plan_id=plan.id,
        effective_date=effective_date,
        termination_date=termination_date,
    )
    db.add(coverage)
    db.flush()
    return coverage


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


def auth_headers(user: User) -> dict[str, str]:
    token = create_token(
        subject=user.identity_subject,
        role=user.role,
        secret=get_settings().auth_secret,
    )
    return {"Authorization": f"Bearer {token}"}


def make_reviewer(
    db: Session,
    *,
    subject: str,
    clinician_type: ClinicianType = ClinicianType.NURSE,
) -> User:
    user = make_user(db, role=UserRole.REVIEWER, subject=subject)
    db.add(
        ReviewerProfile(
            user_id=user.id,
            clinician_type=clinician_type,
            license_number=f"LIC-{subject}",
        )
    )
    db.flush()
    return user
