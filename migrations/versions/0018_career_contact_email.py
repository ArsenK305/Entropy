"""Store an optional recruiter email on each career application."""

from alembic import op
import sqlalchemy as sa


revision = "0018_career_contact_email"
down_revision = "0017_career_activity_request_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "career_applications",
        sa.Column("contact_email", sa.String(254), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("career_applications", "contact_email")
