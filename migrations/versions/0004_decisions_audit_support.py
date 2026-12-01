"""Add decided attribution, audit/support visibility, and submission attempts.

Revision ID: 0004_decisions_audit_support
Revises: 0003_request_submission_support
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_decisions_audit_support"
down_revision: str | None = "0003_request_submission_support"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_prior_auth_requests_request_status"),
        "prior_auth_requests",
        type_="check",
    )
    op.execute(
        sa.text(
            "UPDATE prior_auth_requests SET status = 'decided' "
            "WHERE status IN ('approved', 'partially_approved', 'denied')"
        )
    )

    op.add_column(
        "prior_auth_requests",
        sa.Column("decided_by_user_id", sa.Uuid(), nullable=True),
    )
    op.create_index(
        op.f("ix_prior_auth_requests_decided_by_user_id"),
        "prior_auth_requests",
        ["decided_by_user_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_prior_auth_requests_decided_by_user_id_users"),
        "prior_auth_requests",
        "users",
        ["decided_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.execute(
        sa.text(
            "UPDATE prior_auth_requests AS r "
            "SET decided_by_user_id = ("
            "  SELECT pd.decided_by_user_id "
            "  FROM procedure_decisions AS pd "
            "  WHERE pd.request_id = r.id "
            "  ORDER BY pd.decided_at ASC "
            "  LIMIT 1"
            ") "
            "WHERE r.status = 'decided' AND r.decided_by_user_id IS NULL"
        )
    )
    op.create_check_constraint(
        op.f("ck_prior_auth_requests_request_status"),
        "prior_auth_requests",
        "status IN ('submitted', 'in_review', 'decided')",
    )
    op.create_check_constraint(
        op.f("ck_prior_auth_requests_decided_fields"),
        "prior_auth_requests",
        "(status = 'decided' AND decided_at IS NOT NULL "
        "AND decided_by_user_id IS NOT NULL) OR "
        "(status <> 'decided' AND decided_at IS NULL "
        "AND decided_by_user_id IS NULL)",
    )

    op.create_table(
        "submission_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column(
            "outcome",
            sa.Enum(
                "accepted",
                "rejected",
                name="submission_attempt_outcome",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("request_id", sa.Uuid(), nullable=True),
        sa.Column("request_number", sa.String(length=32), nullable=True),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("practice_id", sa.Uuid(), nullable=True),
        sa.Column("member_id", sa.Uuid(), nullable=True),
        sa.Column("date_of_service", sa.Date(), nullable=True),
        sa.Column("diagnosis_code", sa.String(length=10), nullable=True),
        sa.Column(
            "procedures",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "clinical_note_present",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "errors",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["prior_auth_requests.id"],
            name=op.f("fk_submission_attempts_request_id_prior_auth_requests"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_submission_attempts_actor_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["practice_id"],
            ["practices.id"],
            name=op.f("fk_submission_attempts_practice_id_practices"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_submission_attempts")),
    )
    op.create_index(
        op.f("ix_submission_attempts_correlation_id"),
        "submission_attempts",
        ["correlation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_submission_attempts_outcome"),
        "submission_attempts",
        ["outcome"],
        unique=False,
    )
    op.create_index(
        op.f("ix_submission_attempts_request_id"),
        "submission_attempts",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_submission_attempts_request_number"),
        "submission_attempts",
        ["request_number"],
        unique=False,
    )
    op.create_index(
        op.f("ix_submission_attempts_member_id"),
        "submission_attempts",
        ["member_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_submission_attempts_created_at"),
        "submission_attempts",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("submission_attempts")

    op.drop_constraint(
        op.f("ck_prior_auth_requests_decided_fields"),
        "prior_auth_requests",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_prior_auth_requests_request_status"),
        "prior_auth_requests",
        type_="check",
    )
    op.execute(
        sa.text(
            "UPDATE prior_auth_requests SET status = 'approved' "
            "WHERE status = 'decided'"
        )
    )
    op.drop_constraint(
        op.f("fk_prior_auth_requests_decided_by_user_id_users"),
        "prior_auth_requests",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_prior_auth_requests_decided_by_user_id"),
        table_name="prior_auth_requests",
    )
    op.drop_column("prior_auth_requests", "decided_by_user_id")
    op.create_check_constraint(
        op.f("ck_prior_auth_requests_request_status"),
        "prior_auth_requests",
        "status IN ('submitted', 'in_review', 'approved', "
        "'partially_approved', 'denied')",
    )
