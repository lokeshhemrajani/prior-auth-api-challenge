"""SQLAlchemy domain models.

The model is intentionally normalized around a few business concepts:

* a member is covered by a plan from a payer through a dated coverage;
* a practice may only submit for members linked to it;
* a prior authorization request covers one or more procedures;
* reviewers are users with a clinician profile and explicit conflict data;
* every meaningful workflow step is written to an append-only audit trail.

Enumerations are stored as non-native VARCHAR columns with check constraints so
new values can be added with a normal migration rather than a PostgreSQL type
change.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utcnow
from app.domain.enums import (
    AssignmentEndReason,
    ClinicianType,
    DecisionOutcome,
    ProcedureCodeSystem,
    RequestStatus,
    SubmissionAttemptOutcome,
    UserRole,
)

JSON_TYPE = JSON().with_variant(JSONB, "postgresql")


def _enum(enum_class: type[Any], name: str) -> Enum:
    return Enum(
        enum_class,
        name=name,
        native_enum=False,
        length=32,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda members: [member.value for member in members],
    )


class Practice(Base):
    __tablename__ = "practices"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    timezone: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    users: Mapped[list[User]] = relationship(back_populates="practice")
    member_links: Mapped[list[PatientPracticeLink]] = relationship(back_populates="practice")
    requests: Mapped[list[PriorAuthRequest]] = relationship(back_populates="practice")


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    identity_subject: Mapped[str] = mapped_column(String(200), unique=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[UserRole] = mapped_column(_enum(UserRole, "user_role"))
    practice_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("practices.id", ondelete="RESTRICT"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    practice: Mapped[Practice | None] = relationship(back_populates="users")
    member_profile: Mapped[Member | None] = relationship(
        back_populates="user", uselist=False, foreign_keys="Member.user_id"
    )
    reviewer_profile: Mapped[ReviewerProfile | None] = relationship(
        back_populates="user", uselist=False
    )
    submitted_requests: Mapped[list[PriorAuthRequest]] = relationship(
        back_populates="submitted_by", foreign_keys="PriorAuthRequest.submitted_by_user_id"
    )

    __table_args__ = (
        CheckConstraint(
            "(role = 'provider' AND practice_id IS NOT NULL) OR "
            "(role <> 'provider' AND practice_id IS NULL)",
            name="provider_requires_practice",
        ),
    )


class Member(Base):
    __tablename__ = "members"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_number: Mapped[str] = mapped_column(String(32), unique=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    date_of_birth: Mapped[date] = mapped_column(Date)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), unique=True, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    user: Mapped[User | None] = relationship(
        back_populates="member_profile", foreign_keys=[user_id]
    )
    practice_links: Mapped[list[PatientPracticeLink]] = relationship(back_populates="member")
    coverages: Mapped[list[Coverage]] = relationship(back_populates="member")
    requests: Mapped[list[PriorAuthRequest]] = relationship(back_populates="member")
    reviewer_relationships: Mapped[list[ReviewerPatientRelationship]] = relationship(
        back_populates="member"
    )


class PatientPracticeLink(Base):
    __tablename__ = "patient_practice_links"

    member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("members.id", ondelete="CASCADE"), primary_key=True
    )
    practice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("practices.id", ondelete="CASCADE"), primary_key=True
    )
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    member: Mapped[Member] = relationship(back_populates="practice_links")
    practice: Mapped[Practice] = relationship(back_populates="member_links")


class Payer(Base):
    __tablename__ = "payers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    plans: Mapped[list[Plan]] = relationship(back_populates="payer")


class Plan(Base):
    __tablename__ = "plans"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    payer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payers.id", ondelete="RESTRICT")
    )
    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    payer: Mapped[Payer] = relationship(back_populates="plans")
    coverages: Mapped[list[Coverage]] = relationship(back_populates="plan")

    __table_args__ = (UniqueConstraint("payer_id", "code", name="plan_payer_code"),)


class Coverage(Base):
    __tablename__ = "coverages"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("members.id", ondelete="CASCADE"), index=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("plans.id", ondelete="RESTRICT"), index=True
    )
    effective_date: Mapped[date] = mapped_column(Date)
    termination_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    member: Mapped[Member] = relationship(back_populates="coverages")
    plan: Mapped[Plan] = relationship(back_populates="coverages")
    requests: Mapped[list[PriorAuthRequest]] = relationship(back_populates="coverage")

    __table_args__ = (
        CheckConstraint(
            "termination_date IS NULL OR termination_date >= effective_date",
            name="termination_after_effective",
        ),
        Index("ix_coverages_member_dates", "member_id", "effective_date", "termination_date"),
    )

    def is_active_on(self, service_date: date) -> bool:
        if service_date < self.effective_date:
            return False
        return self.termination_date is None or service_date <= self.termination_date


class ReviewerProfile(Base):
    __tablename__ = "reviewer_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    clinician_type: Mapped[ClinicianType] = mapped_column(
        _enum(ClinicianType, "clinician_type")
    )
    license_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    user: Mapped[User] = relationship(back_populates="reviewer_profile")


class ReviewerPatientRelationship(Base):
    """A reviewer treats this member, so the reviewer must not decide their request."""

    __tablename__ = "reviewer_patient_relationships"

    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("members.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    reviewer: Mapped[User] = relationship()
    member: Mapped[Member] = relationship(back_populates="reviewer_relationships")


class PriorAuthRequest(Base):
    __tablename__ = "prior_auth_requests"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_number: Mapped[str] = mapped_column(String(32), unique=True)
    member_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("members.id", ondelete="RESTRICT"), index=True
    )
    practice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("practices.id", ondelete="RESTRICT"), index=True
    )
    submitted_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    coverage_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("coverages.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    diagnosis_code: Mapped[str] = mapped_column(String(10))
    date_of_service: Mapped[date] = mapped_column(Date)
    status: Mapped[RequestStatus] = mapped_column(
        _enum(RequestStatus, "request_status"),
        default=RequestStatus.SUBMITTED,
        server_default=RequestStatus.SUBMITTED.value,
        index=True,
    )
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), index=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    member: Mapped[Member] = relationship(back_populates="requests")
    practice: Mapped[Practice] = relationship(back_populates="requests")
    submitted_by: Mapped[User] = relationship(
        back_populates="submitted_requests", foreign_keys=[submitted_by_user_id]
    )
    decided_by: Mapped[User | None] = relationship(foreign_keys=[decided_by_user_id])
    coverage: Mapped[Coverage | None] = relationship(back_populates="requests")
    procedures: Mapped[list[RequestedProcedure]] = relationship(
        back_populates="request", cascade="all, delete-orphan"
    )
    clinical_note: Mapped[ClinicalNote | None] = relationship(
        back_populates="request", cascade="all, delete-orphan", uselist=False
    )
    assignments: Mapped[list[RequestAssignment]] = relationship(
        back_populates="request", cascade="all, delete-orphan"
    )
    decisions: Mapped[list[ProcedureDecision]] = relationship(
        back_populates="request", cascade="all, delete-orphan"
    )
    audit_events: Mapped[list[AuditEvent]] = relationship(back_populates="request")
    submission_attempts: Mapped[list[SubmissionAttempt]] = relationship(
        back_populates="request"
    )

    __table_args__ = (
        Index("ix_prior_auth_requests_queue", "status", "submitted_at", "id"),
        CheckConstraint(
            "(status = 'decided' AND decided_at IS NOT NULL "
            "AND decided_by_user_id IS NOT NULL) OR "
            "(status <> 'decided' AND decided_at IS NULL "
            "AND decided_by_user_id IS NULL)",
            name="decided_fields",
        ),
    )

    @property
    def active_assignment(self) -> RequestAssignment | None:
        return next((item for item in self.assignments if item.ended_at is None), None)

    def is_final(self) -> bool:
        return self.status == RequestStatus.DECIDED


class RequestedProcedure(Base):
    __tablename__ = "requested_procedures"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("prior_auth_requests.id", ondelete="CASCADE"), index=True
    )
    code_system: Mapped[ProcedureCodeSystem] = mapped_column(
        _enum(ProcedureCodeSystem, "procedure_code_system")
    )
    code: Mapped[str] = mapped_column(String(10))
    description: Mapped[str | None] = mapped_column(String(300), nullable=True)
    units: Mapped[int] = mapped_column(Integer)

    request: Mapped[PriorAuthRequest] = relationship(back_populates="procedures")
    decision: Mapped[ProcedureDecision | None] = relationship(
        back_populates="request_procedure", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("units >= 1 AND units <= 30", name="units_between_1_and_30"),
        UniqueConstraint("request_id", "code_system", "code", name="request_procedure_code"),
    )


class ClinicalNote(Base):
    __tablename__ = "clinical_notes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("prior_auth_requests.id", ondelete="CASCADE"), unique=True
    )
    body: Mapped[str] = mapped_column(Text)
    author_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    request: Mapped[PriorAuthRequest] = relationship(back_populates="clinical_note")
    author: Mapped[User] = relationship()

    __table_args__ = (CheckConstraint("length(body) > 0", name="body_not_empty"),)


class RequestAssignment(Base):
    __tablename__ = "request_assignments"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("prior_auth_requests.id", ondelete="CASCADE"), index=True
    )
    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    assigned_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[AssignmentEndReason | None] = mapped_column(
        _enum(AssignmentEndReason, "assignment_end_reason"), nullable=True
    )

    request: Mapped[PriorAuthRequest] = relationship(back_populates="assignments")
    reviewer: Mapped[User] = relationship(foreign_keys=[reviewer_id])
    assigned_by: Mapped[User] = relationship(foreign_keys=[assigned_by_user_id])

    __table_args__ = (
        Index(
            "uq_request_assignments_active_request",
            "request_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
            sqlite_where=text("ended_at IS NULL"),
        ),
        CheckConstraint(
            "(ended_at IS NULL AND end_reason IS NULL) OR "
            "(ended_at IS NOT NULL AND end_reason IS NOT NULL)",
            name="end_fields_together",
        ),
    )


class ProcedureDecision(Base):
    __tablename__ = "procedure_decisions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("prior_auth_requests.id", ondelete="CASCADE"), index=True
    )
    request_procedure_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("requested_procedures.id", ondelete="CASCADE"), unique=True
    )
    outcome: Mapped[DecisionOutcome] = mapped_column(_enum(DecisionOutcome, "decision_outcome"))
    decision_reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    internal_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now()
    )

    request: Mapped[PriorAuthRequest] = relationship(back_populates="decisions")
    request_procedure: Mapped[RequestedProcedure] = relationship(back_populates="decision")
    decided_by: Mapped[User] = relationship()

    __table_args__ = (
        CheckConstraint(
            "outcome <> 'denied' OR (decision_reason IS NOT NULL AND length(decision_reason) > 0)",
            name="denial_requires_reason",
        ),
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("prior_auth_requests.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(100))
    details: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), index=True
    )

    request: Mapped[PriorAuthRequest | None] = relationship(back_populates="audit_events")
    actor: Mapped[User | None] = relationship()


class SubmissionAttempt(Base):
    __tablename__ = "submission_attempts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    correlation_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    outcome: Mapped[SubmissionAttemptOutcome] = mapped_column(
        _enum(SubmissionAttemptOutcome, "submission_attempt_outcome"), index=True
    )
    request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("prior_auth_requests.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    request_number: Mapped[str | None] = mapped_column(
        String(32), nullable=True, index=True
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    practice_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("practices.id", ondelete="SET NULL"), nullable=True
    )
    member_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, nullable=True, index=True
    )
    date_of_service: Mapped[date | None] = mapped_column(Date, nullable=True)
    diagnosis_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    procedures: Mapped[list[dict[str, Any]]] = mapped_column(JSON_TYPE, default=list)
    clinical_note_present: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    errors: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON_TYPE, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), index=True
    )

    request: Mapped[PriorAuthRequest | None] = relationship(
        back_populates="submission_attempts"
    )
    actor: Mapped[User | None] = relationship()
    practice: Mapped[Practice | None] = relationship()
