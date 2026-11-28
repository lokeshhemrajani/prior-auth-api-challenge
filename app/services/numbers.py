"""Human-readable request number generation."""

from datetime import datetime

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.models import PriorAuthRequest

REQUEST_NUMBER_SEQUENCE = "prior_auth_request_number_seq"


def next_request_number(db: Session, submitted_at: datetime) -> str:
    """Allocate the next request number.

    PostgreSQL uses a sequence so concurrent submissions cannot collide. SQLite,
    used only by the fast test suite, falls back to a count.
    """
    if db.get_bind().dialect.name == "postgresql":
        sequence_value = db.scalar(
            text(f"SELECT nextval('{REQUEST_NUMBER_SEQUENCE}')")
        )
    else:
        sequence_value = (
            db.scalar(select(func.count()).select_from(PriorAuthRequest)) or 0
        ) + 1

    return f"PA-{submitted_at.year}-{int(sequence_value):06d}"
