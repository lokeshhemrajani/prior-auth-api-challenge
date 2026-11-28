"""Domain enumerations shared by models, policies, and API schemas."""

from enum import StrEnum


class UserRole(StrEnum):
    MEMBER = "member"
    PROVIDER = "provider"
    REVIEWER = "reviewer"
    ADMIN = "admin"


class ClinicianType(StrEnum):
    NURSE = "nurse"
    PHYSICIAN = "physician"


class RequestStatus(StrEnum):
    SUBMITTED = "submitted"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    PARTIALLY_APPROVED = "partially_approved"
    DENIED = "denied"


OPEN_REQUEST_STATUSES = frozenset({RequestStatus.SUBMITTED, RequestStatus.IN_REVIEW})
FINAL_REQUEST_STATUSES = frozenset(
    {RequestStatus.APPROVED, RequestStatus.PARTIALLY_APPROVED, RequestStatus.DENIED}
)


class DecisionOutcome(StrEnum):
    APPROVED = "approved"
    DENIED = "denied"


class ProcedureCodeSystem(StrEnum):
    CPT = "cpt"
    HCPCS = "hcpcs"


class AssignmentEndReason(StrEnum):
    DECIDED = "decided"
    REASSIGNED = "reassigned"
    ADMIN_DECIDED = "admin_decided"


class AuditAction(StrEnum):
    REQUEST_SUBMITTED = "request.submitted"
    REQUEST_ASSIGNED = "request.assigned"
    REQUEST_CLAIMED = "request.claimed"
    REQUEST_REASSIGNED = "request.reassigned"
    REQUEST_DECIDED = "request.decided"
    REQUEST_ASSIGNMENT_CLEARED = "request.assignment_cleared"
