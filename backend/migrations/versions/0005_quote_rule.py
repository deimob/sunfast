"""make the number of costs behind a price a setting, and bound the margin"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

COSTS_BEHIND_A_PRICE = 3  # the business rule: average of the three lowest current costs


def upgrade() -> None:
    rows = op.get_bind().execute(sa.text("SELECT COUNT(*) FROM business_settings")).scalar()
    if rows > 1:
        raise RuntimeError("business_settings must hold at most one row")
    with op.batch_alter_table("business_settings") as batch:
        batch.add_column(sa.Column("quote_sample_size", sa.Integer))
    op.execute(
        sa.text("UPDATE business_settings SET quote_sample_size = :size").bindparams(
            size=COSTS_BEHIND_A_PRICE
        )
    )
    with op.batch_alter_table("business_settings") as batch:
        batch.alter_column("quote_sample_size", existing_type=sa.Integer, nullable=False)
        batch.create_check_constraint(
            "ck_business_margin", "margin_bps >= 0 AND margin_bps < 10000"
        )
        batch.create_check_constraint("ck_business_sample", "quote_sample_size >= 1")


def downgrade() -> None:
    raise RuntimeError("This migration cannot be undone")
