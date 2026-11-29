"""Reviewer queue, claiming, and decision endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.auth.dependencies import Principal, require_permission
from app.auth.permissions import Permission
from app.db.session import get_db
from app.errors import error_responses, workflow_response
from app.policies.requests import can_read_request
from app.schemas.requests import (
    DecisionSubmission,
    QueuePage,
    ReviewRequestDetail,
)
from app.services.errors import WorkflowError
from app.services.queries import get_request, queue_item, review_request_detail
from app.services.review import claim_request, decide_request, get_queue

router = APIRouter(prefix="/v1", tags=["review"])


@router.get(
    "/review/queue",
    response_model=QueuePage,
    responses=error_responses(401, 403, 422),
)
def reviewer_queue(
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.QUEUE_READ))
    ],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
) -> QueuePage | JSONResponse:
    """List unclaimed requests oldest-first, excluding conflicted patients."""
    try:
        requests, next_cursor = get_queue(
            db, principal, limit=limit, cursor=cursor
        )
    except WorkflowError as exc:
        return workflow_response(exc)

    return QueuePage(
        items=[queue_item(request) for request in requests],
        next_cursor=next_cursor,
        limit=limit,
    )


@router.post(
    "/review/queue/{request_id}/claim",
    response_model=ReviewRequestDetail,
    responses=error_responses(401, 403, 404, 409),
)
def claim(
    request_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_CLAIM))
    ],
) -> ReviewRequestDetail | JSONResponse:
    """Claim an unassigned request for the authenticated reviewer."""
    try:
        claim_request(db, principal, request_id)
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


@router.get(
    "/review/requests/{request_id}",
    response_model=ReviewRequestDetail,
    responses=error_responses(401, 403, 404),
)
def get_review_request(
    request_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_READ_ASSIGNED))
    ],
) -> ReviewRequestDetail:
    """Return an assigned request with internal review fields."""
    request = get_request(db, request_id)
    if request is None or not can_read_request(principal, request):
        raise HTTPException(status_code=404, detail="Request not found.")
    return review_request_detail(request)


@router.post(
    "/review/requests/{request_id}/decisions",
    response_model=ReviewRequestDetail,
    responses=error_responses(401, 403, 404, 409, 422),
)
def submit_decision(
    request_id: uuid.UUID,
    payload: DecisionSubmission,
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_DECIDE))
    ],
) -> ReviewRequestDetail | JSONResponse:
    """Submit a final decision for every procedure on the request."""
    try:
        decide_request(db, principal, request_id, payload)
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
