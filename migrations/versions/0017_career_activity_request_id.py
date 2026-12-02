"""Make repeated manual career activity requests idempotent."""

from alembic import op
import sqlalchemy as sa


revision = "0017_career_activity_request_id"
down_revision = "0016_persisted_chat_turn_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "career_application_activity",
        sa.Column("client_request_id", sa.String(36), nullable=True),
    )
    op.create_index(
        "uq_career_activity_client_request_id",
        "career_application_activity",
        ["client_request_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_career_activity_client_request_id",
        table_name="career_application_activity",
    )
    op.drop_column("career_application_activity", "client_request_id")
