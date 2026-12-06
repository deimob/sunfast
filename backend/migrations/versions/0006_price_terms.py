"""store the currency and tax basis of the prices clients see"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

CURRENCY = "MXN"  # the currency every existing price was quoted in
INCLUDES_TAX = False  # existing prices are before VAT


def upgrade() -> None:
    rows = op.get_bind().execute(sa.text("SELECT COUNT(*) FROM business_settings")).scalar()
    if rows > 1:
        raise RuntimeError("business_settings must hold at most one row")
    with op.batch_alter_table("business_settings") as batch:
        batch.add_column(sa.Column("currency", sa.String(3)))
        batch.add_column(sa.Column("prices_include_tax", sa.Boolean))
    op.execute(
        sa.text("UPDATE business_settings SET currency = :c, prices_include_tax = :t").bindparams(
            c=CURRENCY, t=INCLUDES_TAX
        )
    )
    with op.batch_alter_table("business_settings") as batch:
        batch.alter_column("currency", existing_type=sa.String(3), nullable=False)
        batch.alter_column("prices_include_tax", existing_type=sa.Boolean, nullable=False)
        batch.create_check_constraint("ck_business_currency", "length(currency) = 3")


def downgrade() -> None:
    raise RuntimeError("This migration cannot be undone")
