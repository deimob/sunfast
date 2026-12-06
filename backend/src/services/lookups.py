"""Turn the words a person typed into rows: places, statuses and equipment."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.logistics_models import EquipmentType, Place, TripStatus
from core.models import Company
from services.access import AccessError, plain


def resolve_place(session: Session, text: str) -> Place:
    """Find the one place whose name matches; 'Ensenada' finds 'Ensenada, B.C.'."""
    wanted = plain(text)
    places = list(session.scalars(select(Place).order_by(Place.name)))
    exact = [place for place in places if plain(place.name) == wanted]
    matches = exact or [place for place in places if wanted and wanted in plain(place.name)]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise AccessError(f"No known place matches {text!r}.")
    names = ", ".join(place.name for place in matches)
    raise AccessError(f"{text!r} matches several places: {names}. Use the full name.")


def resolve_code(session: Session, model: type[TripStatus | EquipmentType], text: str) -> str:
    """Find a catalogue code from its code or its label."""
    wanted = plain(text)
    rows = session.execute(select(model.code, model.label)).all()
    for code, label in rows:
        if wanted in (plain(code), plain(label)):
            return code
    options = ", ".join(label for _, label in rows)
    raise AccessError(f"{text!r} is not valid. Choose one of: {options}.")


def resolve_company(session: Session, text: str) -> Company:
    """Find the one company whose name matches, ignoring case and accents."""
    wanted = plain(text)
    companies = list(session.scalars(select(Company).order_by(Company.name)))
    matches = [company for company in companies if wanted and wanted in plain(company.name)]
    exact = [company for company in matches if plain(company.name) == wanted]
    matches = exact or matches
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise AccessError(f"No company matches {text!r}.")
    names = ", ".join(company.name for company in matches)
    raise AccessError(f"{text!r} matches several companies: {names}. Use the full name.")
