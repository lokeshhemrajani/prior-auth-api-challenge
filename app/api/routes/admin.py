"""Administrator request oversight and assignment endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.auth.dependencies import Principal, require_permission
from app.auth.permissions import Permission
from app.db.session import get_db
from app.domain.enums import SubmissionAttemptOutcome
from app.errors import error_responses, workflow_response
from app.schemas.requests import (
    AssignmentCreate,
    AuditEventPage,
    RequestPage,
    ReviewRequestDetail,
    SubmissionAttemptPage,
)
from app.services.audit import audit_event_view, list_audit_events
from app.services.errors import WorkflowError
from app.services.queries import (
    get_request,
    list_requests,
    request_summary,
    review_request_detail,
)
from app.services.review import assign_request
from app.services.submission_attempts import (
    list_submission_attempts,
    submission_attempt_view,
)

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.get(
    "/requests",
    response_model=RequestPage,
    responses=error_responses(401, 403),
)
def list_all_requests(
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_READ_ALL))
    ],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    request_number: Annotated[str | None, Query(max_length=32)] = None,
) -> RequestPage:
    """List every request, newest first, optionally filtered by request number."""
    requests, has_more = list_requests(
        db,
        request_number=request_number,
        limit=limit,
        offset=offset,
    )
    return RequestPage(
        items=[request_summary(item) for item in requests],
        limit=limit,
        offset=offset,
        has_more=has_more,
    )


@router.get(
    "/submission-attempts",
    response_model=SubmissionAttemptPage,
    responses=error_responses(401, 403),
)
def list_submission_attempts_endpoint(
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_READ_ALL))
    ],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    correlation_id: Annotated[str | None, Query(max_length=64)] = None,
    request_number: Annotated[str | None, Query(max_length=32)] = None,
    outcome: Annotated[SubmissionAttemptOutcome | None, Query()] = None,
) -> SubmissionAttemptPage:
    """Search submission attempts for support by correlation ID or request number."""
    attempts, has_more = list_submission_attempts(
        db,
        correlation_id=correlation_id,
        request_number=request_number,
        outcome=outcome,
        limit=limit,
        offset=offset,
    )
    return SubmissionAttemptPage(
        items=[submission_attempt_view(attempt) for attempt in attempts],
        limit=limit,
        offset=offset,
        has_more=has_more,
    )


@router.get(
    "/requests/{request_id}/audit",
    response_model=AuditEventPage,
    responses=error_responses(401, 403, 404),
)
def get_request_audit(
    request_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_READ_ALL))
    ],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditEventPage:
    """Return the append-only audit trail for a request."""
    if get_request(db, request_id) is None:
        raise HTTPException(status_code=404, detail="Request not found.")

    events, has_more = list_audit_events(
        db, request_id, limit=limit, offset=offset
    )
    return AuditEventPage(
        items=[audit_event_view(event) for event in events],
        limit=limit,
        offset=offset,
        has_more=has_more,
    )


@router.get(
    "/requests/{request_id}",
    response_model=ReviewRequestDetail,
    responses=error_responses(401, 403, 404),
)
def get_any_request(
    request_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_READ_ALL))
    ],
) -> ReviewRequestDetail:
    """Return a request with clinical and internal review fields."""
    request = get_request(db, request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="Request not found.")
    return review_request_detail(request)


@router.post(
    "/requests/{request_id}/assignment",
    response_model=ReviewRequestDetail,
    responses=error_responses(401, 403, 404, 409, 422),
)
def assign(
    request_id: uuid.UUID,
    payload: AssignmentCreate,
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_ASSIGN))
    ],
) -> ReviewRequestDetail | JSONResponse:
    """Assign or reassign an open request to a reviewer."""
    try:
        assign_request(
            db,
            principal,
            request_id,
            reviewer_id=payload.reviewer_id,
            override_reason=payload.override_reason,
        )
    except WorkflowError as exc:
        return workflow_response(exc)

    db.commit()
    request = get_request(db, request_id)
    if request is None:
        return workflow_response(
            WorkflowError(
                status_code=404, code="request_not_found", detail="Request not found."
            )
        )
    return review_request_detail(request)
