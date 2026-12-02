"""Add semantic event types to task timelines."""

from alembic import op
import sqlalchemy as sa


revision = "0020_task_event_type"
down_revision = "0019_career_outcomes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "task_events",
        sa.Column("event_type", sa.String(length=80), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("task_events", "event_type")
