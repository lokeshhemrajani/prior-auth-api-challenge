import logging
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.logging import get_correlation_id
from app.services.errors import WorkflowError

logger = logging.getLogger(__name__)

PROBLEM_CONTENT_TYPE = "application/problem+json"

_STATUS_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "validation_error",
    429: "too_many_requests",
    500: "internal_error",
    503: "service_unavailable",
}


class FieldError(BaseModel):
    field: str
    code: str
    message: str


class ProblemDetail(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    code: str
    detail: str | None = None
    correlation_id: str | None = None
    errors: list[FieldError] | None = None


def _status_code(status: int) -> str:
    return _STATUS_CODES.get(status, "http_error")


def problem_response(
    *,
    status: int,
    title: str,
    code: str | None = None,
    detail: str | None = None,
    errors: list[FieldError] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = ProblemDetail(
        title=title,
        status=status,
        code=code or _status_code(status),
        detail=detail,
        correlation_id=get_correlation_id(),
        errors=errors,
    )
    return JSONResponse(
        status_code=status,
        content=body.model_dump(exclude_none=True),
        media_type=PROBLEM_CONTENT_TYPE,
        headers=dict(headers) if headers else None,
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else None
        return problem_response(
            status=exc.status_code,
            title=HTTPStatus(exc.status_code).phrase,
            detail=detail,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = [
            FieldError(
                field=".".join(str(part) for part in error.get("loc", ())),
                code=str(error.get("type", "invalid")),
                message=str(error.get("msg", "Invalid value")),
            )
            for error in exc.errors()
        ]
        return problem_response(
            status=422,
            title="Request validation failed",
            code="validation_error",
            detail="One or more fields are invalid.",
            errors=errors,
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception")
        return problem_response(
            status=500,
            title="Internal server error",
            code="internal_error",
            detail="An unexpected error occurred.",
        )


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Build OpenAPI response metadata for problem-detail errors."""
    return {
        status: {
            "description": HTTPStatus(status).phrase,
            "content": {
                PROBLEM_CONTENT_TYPE: {
                    "schema": {"$ref": "#/components/schemas/ProblemDetail"},
                }
            },
        }
        for status in statuses
    }


def workflow_response(exc: WorkflowError) -> JSONResponse:
    return problem_response(
        status=exc.status_code,
        title=HTTPStatus(exc.status_code).phrase,
        code=exc.code,
        detail=exc.detail,
        errors=[
            FieldError(field=issue.field, code=issue.code, message=issue.message)
            for issue in exc.issues
        ],
    )
