"""Track no-response and withdrawn career application outcomes."""

from alembic import op
import sqlalchemy as sa


revision = "0019_career_outcomes"
down_revision = "0018_career_contact_email"
branch_labels = None
depends_on = None


def _replace_status_constraint(status_values: tuple[str, ...]) -> None:
    accepted = ", ".join(f"'{status}'" for status in status_values)
    with op.batch_alter_table("career_applications") as batch_op:
        batch_op.drop_constraint("ck_career_applications_status", type_="check")
        batch_op.create_check_constraint(
            "ck_career_applications_status",
            f"status IN ({accepted})",
        )


def upgrade() -> None:
    _replace_status_constraint((
        "saved",
        "preparing",
        "applied",
        "interview",
        "offer",
        "rejected",
        "no_response",
        "withdrawn",
        "archived",
    ))


def downgrade() -> None:
    # A downgrade cannot retain the new terminal distinctions. Preserve records
    # in the existing closed state before restoring the older database constraint.
    op.execute(
        sa.text(
            "UPDATE career_applications SET status='archived' "
            "WHERE status IN ('no_response', 'withdrawn')"
        )
    )
    _replace_status_constraint((
        "saved",
        "preparing",
        "applied",
        "interview",
        "offer",
        "rejected",
        "archived",
    ))
