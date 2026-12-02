"""Persist accepted chat turns that have not started processing yet."""

from alembic import op
import sqlalchemy as sa


revision = "0016_persisted_chat_turn_jobs"
down_revision = "0015_chat_request_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_turn_jobs",
        sa.Column(
            "turn_id",
            sa.String(),
            sa.ForeignKey("assistant_turns.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="queued"),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.Column("started_at", sa.String(), nullable=True),
        sa.Column("finished_at", sa.String(), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'interrupted')",
            name="ck_chat_turn_jobs_status",
        ),
    )
    op.create_index(
        "ix_chat_turn_jobs_status_created_at",
        "chat_turn_jobs",
        ["status", "created_at", "turn_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_chat_turn_jobs_status_created_at",
        table_name="chat_turn_jobs",
    )
    op.drop_table("chat_turn_jobs")
