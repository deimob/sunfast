"""Trips as each kind of user may see them.

Clients get an explicit list of fields and never touch the internal tables (`trip_costs`,
`providers`). Only the team views add internal data.
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from core.logistics_models import (
    EquipmentType,
    Place,
    Provider,
    Trip,
    TripCost,
    TripDocument,
    TripStatus,
)
from core.models import Company
from services.access import AccessError, Viewer, plain
from services.lookups import resolve_code, resolve_company
from services.price_terms import price_terms

Origin, Destination = aliased(Place), aliased(Place)


def pesos(cents: int) -> float:
    return cents / 100


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def _query(viewer: Viewer):
    query = (
        select(
            Trip,
            Company.name.label("company"),
            Origin.name.label("origin"),
            Destination.name.label("destination"),
            TripStatus.label.label("status"),
            EquipmentType.label.label("equipment"),
        )
        .join(Company, Company.id == Trip.company_id)
        .join(Origin, Origin.id == Trip.origin_id)
        .join(Destination, Destination.id == Trip.destination_id)
        .join(TripStatus, TripStatus.code == Trip.status)
        .join(EquipmentType, EquipmentType.code == Trip.equipment)
    )
    if not viewer.is_team:
        query = query.where(Trip.company_id == viewer.company_id)
    return query


def _summary(row, viewer: Viewer) -> dict[str, Any]:
    trip = row.Trip
    summary = {
        "folio": trip.folio,
        "status": row.status,
        "origin": row.origin,
        "destination": row.destination,
        "equipment": row.equipment,
        "product": trip.product,
        "load_date": _iso(trip.load_date),
        "delivery_date": _iso(trip.delivery_date),
        "price": pesos(trip.client_price_cents),
    }
    if viewer.is_team:
        summary["company"] = row.company
    return summary


def _document(document: TripDocument, viewer: Viewer) -> dict[str, Any]:
    shown = {"name": document.name, "url": document.url}
    if viewer.is_team:
        shown["internal"] = document.internal
    return shown


def list_trips(
    session: Session, viewer: Viewer, status: str | None = None, company: str | None = None
) -> dict[str, Any]:
    query = _query(viewer)
    if company is not None:
        if viewer.is_team:
            query = query.where(Trip.company_id == resolve_company(session, company).id)
        else:
            own = session.scalar(select(Company.name).where(Company.id == viewer.company_id))
            if plain(company) != plain(own or ""):
                raise AccessError("You can only see your own company's trips.")
    if status is not None:
        query = query.where(Trip.status == resolve_code(session, TripStatus, status))
    rows = session.execute(query.order_by(Trip.load_date.desc(), Trip.folio.desc())).all()
    return {**price_terms(session), "trips": [_summary(row, viewer) for row in rows]}


def get_trip(session: Session, viewer: Viewer, folio: str) -> dict[str, Any]:
    row = session.execute(_query(viewer).where(Trip.folio == folio.strip())).first()
    if row is None:
        # Same answer whether the trip does not exist or belongs to another company.
        raise AccessError(f"No trip with folio {folio!r}.")
    trip = row.Trip
    documents = (
        select(TripDocument).where(TripDocument.trip_id == trip.id).order_by(TripDocument.name)
    )
    if not viewer.is_team:
        documents = documents.where(TripDocument.internal.is_(False))
    detail = {
        **_summary(row, viewer),
        "unit": trip.unit,
        "driver": trip.driver,
        "gps_url": trip.gps_url,
        "invoice": trip.invoice,
        **price_terms(session),
        "documents": [_document(doc, viewer) for doc in session.scalars(documents)],
    }
    if viewer.is_team:
        cost = session.execute(
            select(Provider.name, TripCost.cost_cents)
            .join(TripCost, TripCost.provider_id == Provider.id)
            .where(TripCost.trip_id == trip.id)
        ).first()
        detail["provider"] = cost.name if cost else None
        detail["provider_cost"] = pesos(cost.cost_cents) if cost else None
        detail["gross_margin"] = pesos(trip.client_price_cents - cost.cost_cents) if cost else None
    return detail
