"""Audit-trail read queries for compliance and support."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import AuditEvent
from app.schemas.requests import AuditActorView, AuditEventView


def list_audit_events(
    db: Session,
    request_id: uuid.UUID,
    *,
    limit: int,
    offset: int,
) -> tuple[list[AuditEvent], bool]:
    stmt = (
        select(AuditEvent)
        .options(selectinload(AuditEvent.actor))
        .where(AuditEvent.request_id == request_id)
        .order_by(AuditEvent.occurred_at.asc(), AuditEvent.id.asc())
        .offset(offset)
        .limit(limit + 1)
    )
    rows = list(db.scalars(stmt))
    return rows[:limit], len(rows) > limit


def audit_event_view(event: AuditEvent) -> AuditEventView:
    actor = None
    if event.actor is not None:
        actor = AuditActorView(
            id=event.actor.id,
            display_name=event.actor.display_name,
            role=event.actor.role,
        )
    return AuditEventView(
        id=event.id,
        action=event.action,
        actor=actor,
        occurred_at=event.occurred_at,
        correlation_id=event.correlation_id,
        details=event.details,
    )
