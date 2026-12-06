"""record who requested a trip and when"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing trips were loaded from the demo file, so they have neither value.
    with op.batch_alter_table("trips") as batch:
        batch.add_column(sa.Column("requested_by_id", sa.Integer))
        batch.add_column(sa.Column("created_at", sa.DateTime))
        batch.create_foreign_key("fk_trips_requested_by", "users", ["requested_by_id"], ["id"])


def downgrade() -> None:
    raise RuntimeError("This migration cannot be undone")
