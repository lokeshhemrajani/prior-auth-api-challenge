"""Request submission and read schemas."""

import re
import uuid
from datetime import date, datetime
from typing import Any, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from app.domain.enums import (
    DecisionOutcome,
    ProcedureCodeSystem,
    RequestStatus,
    SubmissionAttemptOutcome,
    UserRole,
)

ICD10_PATTERN = re.compile(r"^[A-Z][0-9][A-Z0-9](?:\.[A-Z0-9]{1,4})?$")
CPT_PATTERN = re.compile(r"^[0-9]{5}$")
HCPCS_PATTERN = re.compile(r"^[A-Z][0-9]{4}$")


class ProcedureCreate(BaseModel):
    code_system: ProcedureCodeSystem
    code: str = Field(min_length=1, max_length=10)
    description: str | None = Field(default=None, max_length=300)
    units: int = Field(ge=1, le=30, description="Number of units, between 1 and 30.")

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return value.strip().upper()

    @model_validator(mode="after")
    def validate_code_format(self) -> Self:
        if self.code_system == ProcedureCodeSystem.CPT:
            if not CPT_PATTERN.fullmatch(self.code):
                raise ValueError("CPT codes must be exactly five digits.")
        elif not HCPCS_PATTERN.fullmatch(self.code):
            raise ValueError("HCPCS codes must be one letter followed by four digits.")
        return self


class RequestCreate(BaseModel):
    member_id: uuid.UUID
    diagnosis_code: str = Field(min_length=3, max_length=10)
    date_of_service: date
    procedures: list[ProcedureCreate] = Field(min_length=1, max_length=50)
    clinical_note: str | None = Field(default=None, max_length=20_000)

    @field_validator("diagnosis_code")
    @classmethod
    def normalize_diagnosis(cls, value: str) -> str:
        code = value.strip().upper()
        if not ICD10_PATTERN.fullmatch(code):
            raise ValueError(
                "Diagnosis must be a valid ICD-10 code, for example J45.909."
            )
        return code

    @field_validator("clinical_note")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        note = value.strip()
        return note or None

    @model_validator(mode="after")
    def validate_unique_procedures(self) -> Self:
        seen: set[tuple[ProcedureCodeSystem, str]] = set()
        for procedure in self.procedures:
            key = (procedure.code_system, procedure.code)
            if key in seen:
                raise ValueError(
                    "Each procedure code may appear only once in a request."
                )
            seen.add(key)
        return self


class DecisionView(BaseModel):
    outcome: DecisionOutcome
    decision_reason: str | None
    decided_at: datetime


class ProcedureView(BaseModel):
    id: uuid.UUID
    code_system: ProcedureCodeSystem
    code: str
    description: str | None
    units: int
    decision: DecisionView | None


class MemberView(BaseModel):
    id: uuid.UUID
    member_number: str
    first_name: str
    last_name: str


class PracticeView(BaseModel):
    id: uuid.UUID
    name: str
    timezone: str


class CoverageView(BaseModel):
    plan_name: str
    payer_name: str
    effective_date: date
    termination_date: date | None


class RequestSummary(BaseModel):
    id: uuid.UUID
    request_number: str
    status: RequestStatus
    diagnosis_code: str
    date_of_service: date
    submitted_at: datetime
    member: MemberView
    procedures: list[ProcedureView]


class RequestDetail(RequestSummary):
    practice: PracticeView
    coverage: CoverageView | None
    clinical_note: str | None


class RequestPage(BaseModel):
    items: list[RequestSummary]
    limit: int
    offset: int
    has_more: bool


class QueueItem(BaseModel):
    id: uuid.UUID
    request_number: str
    submitted_at: datetime
    date_of_service: date
    diagnosis_code: str
    member: MemberView
    practice: PracticeView
    procedures: list[ProcedureView]


class QueuePage(BaseModel):
    items: list[QueueItem]
    next_cursor: str | None
    limit: int


class AssignmentCreate(BaseModel):
    reviewer_id: uuid.UUID
    override_reason: str | None = Field(default=None, max_length=1000)

    @field_validator("override_reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        reason = value.strip()
        return reason or None


class ProcedureDecisionCreate(BaseModel):
    request_procedure_id: uuid.UUID
    outcome: DecisionOutcome
    decision_reason: str | None = Field(default=None, max_length=1000)
    internal_note: str | None = Field(default=None, max_length=20_000)

    @field_validator("decision_reason", "internal_note")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        return text or None

    @model_validator(mode="after")
    def denial_requires_reason(self) -> Self:
        if self.outcome == DecisionOutcome.DENIED and not self.decision_reason:
            raise ValueError("A denial requires a decision reason.")
        return self


class DecisionSubmission(BaseModel):
    decisions: list[ProcedureDecisionCreate] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_procedures(self) -> Self:
        seen: set[uuid.UUID] = set()
        for decision in self.decisions:
            if decision.request_procedure_id in seen:
                raise ValueError(
                    "Each procedure may be decided only once in a submission."
                )
            seen.add(decision.request_procedure_id)
        return self


class InternalDecisionView(BaseModel):
    outcome: DecisionOutcome
    decision_reason: str | None
    internal_note: str | None
    decided_by_user_id: uuid.UUID
    decided_at: datetime


class ReviewProcedureView(BaseModel):
    id: uuid.UUID
    code_system: ProcedureCodeSystem
    code: str
    description: str | None
    units: int
    decision: InternalDecisionView | None


class ReviewRequestDetail(BaseModel):
    id: uuid.UUID
    request_number: str
    status: RequestStatus
    diagnosis_code: str
    date_of_service: date
    submitted_at: datetime
    decided_at: datetime | None
    decided_by_user_id: uuid.UUID | None
    member: MemberView
    practice: PracticeView
    coverage: CoverageView | None
    procedures: list[ReviewProcedureView]
    clinical_note: str | None


class AuditActorView(BaseModel):
    id: uuid.UUID
    display_name: str
    role: UserRole


class AuditEventView(BaseModel):
    id: uuid.UUID
    action: str
    actor: AuditActorView | None
    occurred_at: datetime
    correlation_id: str | None
    details: dict[str, Any]


class AuditEventPage(BaseModel):
    items: list[AuditEventView]
    limit: int
    offset: int
    has_more: bool


class SubmissionAttemptView(BaseModel):
    id: uuid.UUID
    correlation_id: str | None
    outcome: SubmissionAttemptOutcome
    request_id: uuid.UUID | None
    request_number: str | None
    actor_user_id: uuid.UUID | None
    practice_id: uuid.UUID | None
    member_id: uuid.UUID | None
    date_of_service: date | None
    diagnosis_code: str | None
    procedures: list[dict[str, Any]]
    clinical_note_present: bool
    errors: list[dict[str, Any]] | None
    created_at: datetime


class SubmissionAttemptPage(BaseModel):
    items: list[SubmissionAttemptView]
    limit: int
    offset: int
    has_more: bool
