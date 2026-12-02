"""Add planned actions to career applications."""

from alembic import op
import sqlalchemy as sa


revision = "0021_career_action_items"
down_revision = "0020_task_event_type"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "career_application_action_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "application_id",
            sa.String(length=64),
            sa.ForeignKey("career_applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("due_date", sa.String(length=10), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default="planned",
        ),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "status IN ('planned', 'completed', 'cancelled')",
            name="ck_career_application_action_items_status",
        ),
        sa.CheckConstraint(
            "length(due_date) = 10",
            name="ck_career_application_action_items_due_date_length",
        ),
    )
    op.create_index(
        "ix_career_action_items_application_status_due",
        "career_application_action_items",
        ["application_id", "status", "due_date", "created_at", "id"],
    )
    op.create_index(
        "ix_career_action_items_status_due",
        "career_application_action_items",
        ["status", "due_date", "application_id", "created_at", "id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_career_action_items_status_due",
        table_name="career_application_action_items",
    )
    op.drop_index(
        "ix_career_action_items_application_status_due",
        table_name="career_application_action_items",
    )
    op.drop_table("career_application_action_items")
