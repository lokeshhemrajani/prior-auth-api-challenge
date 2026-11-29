"""Provider submission and scoped request read endpoints."""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.auth.dependencies import Principal, require_permission
from app.auth.permissions import Permission
from app.db.session import get_db
from app.domain.enums import SubmissionAttemptOutcome
from app.errors import error_responses, workflow_response
from app.policies.requests import can_read_request
from app.schemas.requests import (
    RequestCreate,
    RequestDetail,
    RequestPage,
)
from app.services.queries import (
    get_request,
    list_requests,
    request_detail,
    request_summary,
)
from app.services.submission import (
    SubmissionRejected,
    ValidationIssue,
    submit_request,
)
from app.services.submission_attempts import record_submission_attempt

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["requests"])


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Request not found.")


def _log_rejection(
    principal: Principal, payload: RequestCreate, issues: list[ValidationIssue]
) -> None:
    logger.warning(
        "Request submission rejected",
        extra={
            "extra_fields": {
                "event": "request_submission_rejected",
                "actor_user_id": str(principal.user_id),
                "practice_id": str(principal.practice_id)
                if principal.practice_id
                else None,
                "member_id": str(payload.member_id),
                "date_of_service": payload.date_of_service.isoformat(),
                "diagnosis_code": payload.diagnosis_code,
                "procedures": [
                    {
                        "code_system": item.code_system.value,
                        "code": item.code,
                        "units": item.units,
                    }
                    for item in payload.procedures
                ],
                "clinical_note_present": payload.clinical_note is not None,
                "errors": [
                    {
                        "field": issue.field,
                        "code": issue.code,
                        "message": issue.message,
                    }
                    for issue in issues
                ],
            }
        },
    )


@router.post(
    "/requests",
    response_model=RequestDetail,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 403, 422),
)
def create_request(
    payload: RequestCreate,
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_SUBMIT))
    ],
) -> RequestDetail | JSONResponse:
    """Submit a prior authorization request for a linked member."""
    try:
        request = submit_request(db, principal, payload)
    except SubmissionRejected as exc:
        record_submission_attempt(
            db,
            principal,
            payload,
            outcome=SubmissionAttemptOutcome.REJECTED,
            errors=[
                {
                    "field": issue.field,
                    "code": issue.code,
                    "message": issue.message,
                }
                for issue in exc.issues
            ],
        )
        db.commit()
        _log_rejection(principal, payload, exc.issues)
        return workflow_response(exc)

    db.commit()
    return request_detail(request, include_clinical_note=True)


@router.get(
    "/me/requests",
    response_model=RequestPage,
    responses=error_responses(401, 403),
)
def list_my_requests(
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_READ_OWN))
    ],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RequestPage:
    """List the authenticated member's own requests."""
    if principal.member_id is None:
        raise HTTPException(
            status_code=403,
            detail="This account is not linked to a member record.",
        )

    requests, has_more = list_requests(
        db, member_id=principal.member_id, limit=limit, offset=offset
    )
    return RequestPage(
        items=[request_summary(item) for item in requests],
        limit=limit,
        offset=offset,
        has_more=has_more,
    )


@router.get(
    "/me/requests/{request_id}",
    response_model=RequestDetail,
    responses=error_responses(401, 403, 404),
)
def get_my_request(
    request_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_READ_OWN))
    ],
) -> RequestDetail:
    """Return one of the member's own requests with internal fields redacted."""
    if principal.member_id is None:
        raise HTTPException(
            status_code=403,
            detail="This account is not linked to a member record.",
        )

    request = get_request(db, request_id)
    if (
        request is None
        or request.member_id != principal.member_id
        or not can_read_request(principal, request)
    ):
        raise _not_found()

    return request_detail(request, include_clinical_note=False)


@router.get(
    "/practice/requests",
    response_model=RequestPage,
    responses=error_responses(401, 403),
)
def list_practice_requests(
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_READ_PRACTICE))
    ],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RequestPage:
    """List requests submitted by the caller's practice."""
    if principal.practice_id is None:
        raise HTTPException(
            status_code=403,
            detail="This account is not linked to a practice.",
        )

    requests, has_more = list_requests(
        db, practice_id=principal.practice_id, limit=limit, offset=offset
    )
    return RequestPage(
        items=[request_summary(item) for item in requests],
        limit=limit,
        offset=offset,
        has_more=has_more,
    )


@router.get(
    "/practice/requests/{request_id}",
    response_model=RequestDetail,
    responses=error_responses(401, 403, 404),
)
def get_practice_request(
    request_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    principal: Annotated[
        Principal, Depends(require_permission(Permission.REQUESTS_READ_PRACTICE))
    ],
) -> RequestDetail:
    """Return a request visible to the caller's practice."""
    if principal.practice_id is None:
        raise HTTPException(
            status_code=403,
            detail="This account is not linked to a practice.",
        )

    request = get_request(db, request_id)
    if (
        request is None
        or request.practice_id != principal.practice_id
        or not can_read_request(principal, request)
    ):
        raise _not_found()

    return request_detail(request, include_clinical_note=True)
