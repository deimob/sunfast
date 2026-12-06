"""Tables for trips, their documents, internal costs and provider price quotes.

Money is stored as whole centavos (integers), never floats.
"""

from datetime import date, datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.models import Base


class TripStatus(Base):
    """Code-bound catalogue of trip states. Changes only by migration."""

    __tablename__ = "trip_statuses"

    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    label: Mapped[str] = mapped_column(String(50), unique=True)


class EquipmentType(Base):
    """Code-bound catalogue of trailer types. Changes only by migration."""

    __tablename__ = "equipment_types"

    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    label: Mapped[str] = mapped_column(String(50), unique=True)


class Provider(Base):
    """A transport company that carries loads for us. Never shown to clients."""

    __tablename__ = "providers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)


class Place(Base):
    """A city used as trip origin or destination."""

    __tablename__ = "places"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)


class BusinessSetting(Base):
    """The one row of business parameters. A missing row is an error where it is needed."""

    __tablename__ = "business_settings"
    __table_args__ = (
        CheckConstraint("margin_bps >= 0 AND margin_bps < 10000", name="ck_business_margin"),
        CheckConstraint("quote_sample_size >= 1", name="ck_business_sample"),
        CheckConstraint("length(currency) = 3", name="ck_business_currency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    margin_bps: Mapped[int]  # share of the price that is margin, in hundredths of a percent
    quote_sample_size: Mapped[int]  # how many of the lowest current costs set a price
    currency: Mapped[str] = mapped_column(String(3))  # ISO 4217 code of every price shown
    prices_include_tax: Mapped[bool]  # whether shown prices already contain VAT


class Trip(Base):
    """A load moved for a client company. Nothing here is internal; see TripCost."""

    __tablename__ = "trips"
    __table_args__ = (
        CheckConstraint("origin_id <> destination_id", name="ck_trips_route"),
        CheckConstraint(
            "delivery_date IS NULL OR delivery_date >= load_date", name="ck_trips_dates"
        ),
        CheckConstraint("client_price_cents >= 0", name="ck_trips_price"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    folio: Mapped[str] = mapped_column(String(20), unique=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    status: Mapped[str] = mapped_column(ForeignKey("trip_statuses.code"))
    origin_id: Mapped[int] = mapped_column(ForeignKey("places.id"))
    destination_id: Mapped[int] = mapped_column(ForeignKey("places.id"))
    equipment: Mapped[str] = mapped_column(ForeignKey("equipment_types.code"))
    product: Mapped[str] = mapped_column(String(200))
    load_date: Mapped[date]
    delivery_date: Mapped[date | None]
    unit: Mapped[str | None] = mapped_column(String(50))
    driver: Mapped[str | None] = mapped_column(String(100))
    gps_url: Mapped[str | None] = mapped_column(String(500))
    invoice: Mapped[str | None] = mapped_column(String(50))
    client_price_cents: Mapped[int]
    # Set only for trips requested through the tools; null for loaded demo data.
    requested_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime | None]


class TripCost(Base):
    """INTERNAL: what a provider charges us for a trip. Clients must never read this table."""

    __tablename__ = "trip_costs"
    __table_args__ = (CheckConstraint("cost_cents >= 0", name="ck_trip_costs_cost"),)

    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id"), primary_key=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("providers.id"))
    cost_cents: Mapped[int]


class TripDocument(Base):
    """A file linked to a trip. Rows with `internal` set are for the team only."""

    __tablename__ = "trip_documents"
    __table_args__ = (UniqueConstraint("trip_id", "name", name="uq_trip_documents_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(500))
    internal: Mapped[bool]


class ProviderCost(Base):
    """INTERNAL: a provider's price quote for a route; valid for `valid_days` from `quoted_on`."""

    __tablename__ = "provider_costs"
    __table_args__ = (
        UniqueConstraint(
            "provider_id",
            "origin_id",
            "destination_id",
            "equipment",
            "quoted_on",
            name="uq_provider_costs_quote",
        ),
        CheckConstraint("cost_cents > 0 AND valid_days > 0", name="ck_provider_costs_values"),
        CheckConstraint("origin_id <> destination_id", name="ck_provider_costs_route"),
        Index("ix_provider_costs_route", "origin_id", "destination_id", "equipment"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("providers.id"))
    origin_id: Mapped[int] = mapped_column(ForeignKey("places.id"))
    destination_id: Mapped[int] = mapped_column(ForeignKey("places.id"))
    equipment: Mapped[str] = mapped_column(ForeignKey("equipment_types.code"))
    cost_cents: Mapped[int]
    quoted_on: Mapped[date]
    valid_days: Mapped[int]
