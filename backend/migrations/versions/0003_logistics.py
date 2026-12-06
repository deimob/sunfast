"""companies, trips, documents, provider costs; roles on users"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

STATUSES = [
    ("to_confirm", "Por confirmar"),
    ("in_transit", "En tránsito"),
    ("delivered", "Entregado"),
    ("invoiced", "Facturado"),
]
EQUIPMENT = [("dry", "Seco"), ("refrigerated", "Refrigerado")]


def _catalogue(name: str, rows: list[tuple[str, str]]) -> None:
    table = op.create_table(
        name,
        sa.Column("code", sa.String(20), primary_key=True),
        sa.Column("label", sa.String(50), nullable=False, unique=True),
    )
    op.bulk_insert(table, [{"code": code, "label": label} for code, label in rows])


def _named(name: str) -> None:
    op.create_table(
        name,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False, unique=True),
    )


def upgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM users")).scalar():
        raise RuntimeError("users exist; they need a role and company, so remove them first")
    _named("companies")
    _named("providers")
    _named("places")
    _catalogue("trip_statuses", STATUSES)
    _catalogue("equipment_types", EQUIPMENT)
    op.create_table(
        "business_settings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("margin_bps", sa.Integer, nullable=False),
    )
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("role", sa.String(10), nullable=False))
        batch.add_column(sa.Column("company_id", sa.Integer))
        batch.create_foreign_key("fk_users_company", "companies", ["company_id"], ["id"])
        batch.create_check_constraint(
            "ck_users_role_company",
            (
                "(role = 'client' AND company_id IS NOT NULL)"
                " OR (role = 'team' AND company_id IS NULL)"
            ),
        )
    op.create_table(
        "trips",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("folio", sa.String(20), nullable=False, unique=True),
        sa.Column("company_id", sa.Integer, sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("status", sa.String(20), sa.ForeignKey("trip_statuses.code"), nullable=False),
        sa.Column("origin_id", sa.Integer, sa.ForeignKey("places.id"), nullable=False),
        sa.Column("destination_id", sa.Integer, sa.ForeignKey("places.id"), nullable=False),
        sa.Column(
            "equipment", sa.String(20), sa.ForeignKey("equipment_types.code"), nullable=False
        ),
        sa.Column("product", sa.String(200), nullable=False),
        sa.Column("load_date", sa.Date, nullable=False),
        sa.Column("delivery_date", sa.Date),
        sa.Column("unit", sa.String(50)),
        sa.Column("driver", sa.String(100)),
        sa.Column("gps_url", sa.String(500)),
        sa.Column("invoice", sa.String(50)),
        sa.Column("client_price_cents", sa.Integer, nullable=False),
        sa.CheckConstraint("origin_id <> destination_id", name="ck_trips_route"),
        sa.CheckConstraint(
            "delivery_date IS NULL OR delivery_date >= load_date", name="ck_trips_dates"
        ),
        sa.CheckConstraint("client_price_cents >= 0", name="ck_trips_price"),
    )
    op.create_index("ix_trips_company_id", "trips", ["company_id"])
    op.create_table(
        "trip_costs",
        sa.Column("trip_id", sa.Integer, sa.ForeignKey("trips.id"), primary_key=True),
        sa.Column("provider_id", sa.Integer, sa.ForeignKey("providers.id"), nullable=False),
        sa.Column("cost_cents", sa.Integer, nullable=False),
        sa.CheckConstraint("cost_cents >= 0", name="ck_trip_costs_cost"),
    )
    op.create_table(
        "trip_documents",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("trip_id", sa.Integer, sa.ForeignKey("trips.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("url", sa.String(500), nullable=False),
        sa.Column("internal", sa.Boolean, nullable=False),
        sa.UniqueConstraint("trip_id", "name", name="uq_trip_documents_name"),
    )
    op.create_index("ix_trip_documents_trip_id", "trip_documents", ["trip_id"])
    op.create_table(
        "provider_costs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("provider_id", sa.Integer, sa.ForeignKey("providers.id"), nullable=False),
        sa.Column("origin_id", sa.Integer, sa.ForeignKey("places.id"), nullable=False),
        sa.Column("destination_id", sa.Integer, sa.ForeignKey("places.id"), nullable=False),
        sa.Column(
            "equipment", sa.String(20), sa.ForeignKey("equipment_types.code"), nullable=False
        ),
        sa.Column("cost_cents", sa.Integer, nullable=False),
        sa.Column("quoted_on", sa.Date, nullable=False),
        sa.Column("valid_days", sa.Integer, nullable=False),
        sa.UniqueConstraint(
            "provider_id",
            "origin_id",
            "destination_id",
            "equipment",
            "quoted_on",
            name="uq_provider_costs_quote",
        ),
        sa.CheckConstraint("cost_cents > 0 AND valid_days > 0", name="ck_provider_costs_values"),
        sa.CheckConstraint("origin_id <> destination_id", name="ck_provider_costs_route"),
    )
    op.create_index(
        "ix_provider_costs_route", "provider_costs", ["origin_id", "destination_id", "equipment"]
    )


def downgrade() -> None:
    raise RuntimeError("This migration cannot be undone")
