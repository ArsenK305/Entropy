"""Add an optional interest rating to career applications."""

from alembic import op
import sqlalchemy as sa


revision = "0023_career_interest_rating"
down_revision = "0022_career_message_drafts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("career_applications") as batch_op:
        batch_op.add_column(sa.Column("interest_rating", sa.Integer(), nullable=True))
        batch_op.create_check_constraint(
            "ck_career_applications_interest_rating",
            "interest_rating IS NULL OR interest_rating BETWEEN 1 AND 5",
        )


def downgrade() -> None:
    with op.batch_alter_table("career_applications") as batch_op:
        batch_op.drop_constraint(
            "ck_career_applications_interest_rating", type_="check"
        )
        batch_op.drop_column("interest_rating")
