"""Workflow errors that map cleanly to problem-detail responses."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ValidationIssue:
    field: str
    code: str
    message: str


class WorkflowError(Exception):
    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        detail: str,
        issues: list[ValidationIssue] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.issues = issues or []
