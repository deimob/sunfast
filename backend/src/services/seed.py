"""Load demo data (a JSON file) into the database.

Insert-only: anything that already exists is left exactly as it is (AGENTS.md directive 14).
The file uses Spanish keys and labels; they are mapped to the English tables here.
"""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.logistics_models import (
    BusinessSetting,
    EquipmentType,
    Place,
    Provider,
    ProviderCost,
    Trip,
    TripCost,
    TripDocument,
    TripStatus,
)
from core.models import Company, User
from services import accounts

ROLES = {"cliente": "client", "equipo": "team"}


class SeedError(ValueError):
    """The file refers to something that does not exist."""


def _cents(amount: int | float) -> int:
    return round(amount * 100)


def _get_or_add(session: Session, model, name: str | None):
    """Return the row with this name, creating it if it is missing."""
    if name is None:
        return None
    row = session.scalar(select(model).where(model.name == name))
    if row is None:
        row = model(name=name)
        session.add(row)
        session.flush()
    return row


def _catalogue(session: Session, model, label: str, what: str) -> str:
    code = session.scalar(select(model.code).where(model.label == label))
    if code is None:
        raise SeedError(f"Unknown {what}: {label!r}")
    return code


def _users(session: Session, rows: list[dict]) -> int:
    added = 0
    for row in rows:
        _get_or_add(session, Company, row["empresa"])
        if session.scalar(select(User.id).where(User.email == row["email"].lower())):
            continue
        accounts.create_user(
            session, row["email"], row["nombre"], ROLES[row["rol"]], row["empresa"], row["codigo"]
        )
        added += 1
    return added


def _trip(session: Session, row: dict) -> bool:
    if session.scalar(select(Trip.id).where(Trip.folio == row["folio"])):
        return False
    trip = Trip(
        folio=row["folio"],
        company_id=_get_or_add(session, Company, row["empresa"]).id,
        status=_catalogue(session, TripStatus, row["estado"], "status"),
        origin_id=_get_or_add(session, Place, row["origen"]).id,
        destination_id=_get_or_add(session, Place, row["destino"]).id,
        equipment=_catalogue(session, EquipmentType, row["equipo"], "equipment"),
        product=row["producto"],
        load_date=date.fromisoformat(row["fecha_carga"]),
        delivery_date=date.fromisoformat(row["fecha_entrega"]) if row["fecha_entrega"] else None,
        unit=row["unidad"],
        driver=row["operador"],
        gps_url=row["gps_url"],
        invoice=row.get("factura"),
        client_price_cents=_cents(row["precio_cliente"]),
    )
    session.add(trip)
    session.flush()
    internal = row["interno"]
    if internal["proveedor"] is not None:
        session.add(
            TripCost(
                trip_id=trip.id,
                provider_id=_get_or_add(session, Provider, internal["proveedor"]).id,
                cost_cents=_cents(internal["costo_proveedor"]),
            )
        )
    for document in row["documentos"]:
        session.add(
            TripDocument(
                trip_id=trip.id,
                name=document["nombre"],
                url=document["url"],
                internal=document["interno"],
            )
        )
    return True


def _provider_cost(session: Session, row: dict) -> bool:
    quote = {
        "provider_id": _get_or_add(session, Provider, row["proveedor"]).id,
        "origin_id": _get_or_add(session, Place, row["origen"]).id,
        "destination_id": _get_or_add(session, Place, row["destino"]).id,
        "equipment": _catalogue(session, EquipmentType, row["equipo"], "equipment"),
        "quoted_on": date.fromisoformat(row["fecha"]),
    }
    if session.scalar(select(ProviderCost.id).filter_by(**quote)):
        return False
    session.add(
        ProviderCost(cost_cents=_cents(row["costo"]), valid_days=row["vigencia_dias"], **quote)
    )
    return True


def load(session: Session, data: dict) -> dict[str, int]:
    """Insert what is missing; returns how many rows of each kind were added."""
    added = {"users": _users(session, data["usuarios"])}
    if session.get(BusinessSetting, 1) is None:
        session.add(
            BusinessSetting(
                id=1,
                margin_bps=round(data["margen"] * 10_000),
                quote_sample_size=data["costos_para_cotizar"],
                currency=data["moneda"],
                prices_include_tax=data["precios_incluyen_iva"],
            )
        )
    added["trips"] = sum(_trip(session, row) for row in data["viajes"])
    added["provider_costs"] = sum(_provider_cost(session, row) for row in data["costos_proveedor"])
    session.commit()
    return added
