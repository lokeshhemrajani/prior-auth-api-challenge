"""Add coverage snapshot and request-number sequence.

Revision ID: 0003_request_submission_support
Revises: 0002_domain_schema
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_request_submission_support"
down_revision: str | None = "0002_domain_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "prior_auth_requests", sa.Column("coverage_id", sa.Uuid(), nullable=True)
    )
    op.create_index(
        op.f("ix_prior_auth_requests_coverage_id"),
        "prior_auth_requests",
        ["coverage_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_prior_auth_requests_coverage_id_coverages"),
        "prior_auth_requests",
        "coverages",
        ["coverage_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.execute(
        sa.text(
            "CREATE SEQUENCE prior_auth_request_number_seq "
            "START WITH 1 INCREMENT BY 1"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP SEQUENCE prior_auth_request_number_seq"))
    op.drop_constraint(
        op.f("fk_prior_auth_requests_coverage_id_coverages"),
        "prior_auth_requests",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_prior_auth_requests_coverage_id"),
        table_name="prior_auth_requests",
    )
    op.drop_column("prior_auth_requests", "coverage_id")
