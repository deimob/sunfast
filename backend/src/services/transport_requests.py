"""A client (or the team, for a client) asks for a trip.

The trip is created at once, as "to confirm", with the price fixed from today's current quote.
There is no approval step yet; rules that accept or refuse a request are to be added later.
"""

from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.clock import utcnow
from core.logistics_models import EquipmentType, Trip
from core.models import Company
from services import quotes, trips
from services.access import AccessError, Viewer, plain
from services.lookups import resolve_code, resolve_company, resolve_place

MAX_PRODUCT_LENGTH = 200  # the width of trips.product
FOLIO_ATTEMPTS = 3
FIRST_STATUS = "to_confirm"


def _company_id(session: Session, viewer: Viewer, company: str | None) -> int:
    if viewer.is_team:
        if company is None:
            raise AccessError("Say which company this request is for.")
        return resolve_company(session, company).id
    own = session.scalar(select(Company.name).where(Company.id == viewer.company_id))
    if company is not None and plain(company) != plain(own or ""):
        raise AccessError("You can only request trips for your own company.")
    return viewer.company_id


def _load_date(text: str, today: date) -> date:
    try:
        day = date.fromisoformat(text.strip())
    except ValueError:
        raise AccessError("The load date must look like 2026-12-31.") from None
    if day < today:
        raise AccessError(f"The load date cannot be in the past; today is {today.isoformat()}.")
    return day


def _product(text: str) -> str:
    product = " ".join(text.split())
    if not product or len(product) > MAX_PRODUCT_LENGTH:
        raise AccessError(f"Describe the product in 1 to {MAX_PRODUCT_LENGTH} characters.")
    return product


def _next_folio(session: Session) -> str:
    numbers = [int(folio) for folio in session.scalars(select(Trip.folio)) if folio.isdigit()]
    return str(max(numbers, default=0) + 1)


def request_transport(
    session: Session,
    viewer: Viewer,
    origin: str,
    destination: str,
    equipment: str,
    product: str,
    load_date: str,
    company: str | None,
    today: date,
) -> dict[str, Any]:
    company_id = _company_id(session, viewer, company)
    origin_place = resolve_place(session, origin)
    destination_place = resolve_place(session, destination)
    if origin_place.id == destination_place.id:
        raise AccessError("The origin and the destination must be different.")
    equipment_code = resolve_code(session, EquipmentType, equipment)
    product = _product(product)
    day = _load_date(load_date, today)

    same_request = select(Trip.folio).where(
        Trip.company_id == company_id,
        Trip.status == FIRST_STATUS,
        Trip.origin_id == origin_place.id,
        Trip.destination_id == destination_place.id,
        Trip.equipment == equipment_code,
        func.lower(Trip.product) == product.lower(),
        Trip.load_date == day,
    )
    existing = session.scalar(same_request)
    if existing is not None:
        return _answer(session, viewer, existing, created=False)

    price = quotes.current_price_cents(
        session, origin_place.id, destination_place.id, equipment_code, today
    )
    if price is None:
        raise AccessError(
            "There is no automatic price for this route, so it cannot be requested. "
            "Ask the team to quote it."
        )
    for attempt in range(FOLIO_ATTEMPTS):
        folio = _next_folio(session)
        session.add(
            Trip(
                folio=folio,
                company_id=company_id,
                status=FIRST_STATUS,
                origin_id=origin_place.id,
                destination_id=destination_place.id,
                equipment=equipment_code,
                product=product,
                load_date=day,
                client_price_cents=price,
                requested_by_id=viewer.user_id,
                created_at=utcnow(),
            )
        )
        try:
            session.commit()
            return _answer(session, viewer, folio, created=True)
        except IntegrityError:  # another request took this folio first
            session.rollback()
            if attempt == FOLIO_ATTEMPTS - 1:
                raise
    raise AssertionError("unreachable")


def _answer(session: Session, viewer: Viewer, folio: str, created: bool) -> dict[str, Any]:
    message = (
        "Request registered with the status shown. A carrier is assigned later and the status "
        "changes then; ask for this folio to see updates."
        if created
        else "This request was already registered; nothing new was created."
    )
    return {"created": created, "message": message, "trip": trips.get_trip(session, viewer, folio)}
