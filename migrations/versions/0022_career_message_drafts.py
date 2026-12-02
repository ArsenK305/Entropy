"""Keep editable career message drafts in the local database."""

from alembic import op
import sqlalchemy as sa


revision = "0022_career_message_drafts"
down_revision = "0021_career_action_items"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "career_application_message_drafts",
        sa.Column(
            "application_id",
            sa.String(length=64),
            sa.ForeignKey("career_applications.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "length(body) BETWEEN 1 AND 2000",
            name="ck_career_message_draft_body_length",
        ),
    )


def downgrade() -> None:
    op.drop_table("career_application_message_drafts")
