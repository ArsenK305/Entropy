"""Make repeated chat submissions return the original assistant turn."""

from alembic import op
import sqlalchemy as sa


revision = "0015_chat_request_idempotency"
down_revision = "0014_career_activity_notes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "assistant_turns",
        sa.Column("client_request_id", sa.String(), nullable=True),
    )
    op.create_index(
        "uq_assistant_turns_client_request_id",
        "assistant_turns",
        ["client_request_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_assistant_turns_client_request_id",
        table_name="assistant_turns",
    )
    op.drop_column("assistant_turns", "client_request_id")
