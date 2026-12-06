"""Price quotes: the cheapest current provider cost plus the margin.

All numbers are computed here, never typed by a model (AGENTS.md directive 19).
"""

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.config import MissingSettingError
from core.logistics_models import (
    BusinessSetting,
    EquipmentType,
    Provider,
    ProviderCost,
)
from services.access import Viewer
from services.lookups import resolve_code, resolve_place
from services.trips import pesos

BPS = 10_000


def price_with_margin(cost_cents: int, margin_bps: int) -> int:
    """Cost plus margin over cost, rounded to the nearest centavo (half up)."""
    return (cost_cents * (BPS + margin_bps) + BPS // 2) // BPS


def _current_quotes(session: Session, route: tuple[int, int, str], today: date) -> list[dict]:
    """Each provider's latest quote that has not expired, cheapest first."""
    origin_id, destination_id, equipment = route
    rows = session.execute(
        select(Provider.name, ProviderCost)
        .join(ProviderCost, ProviderCost.provider_id == Provider.id)
        .where(
            ProviderCost.origin_id == origin_id,
            ProviderCost.destination_id == destination_id,
            ProviderCost.equipment == equipment,
            ProviderCost.quoted_on <= today,
        )
        .order_by(ProviderCost.quoted_on.desc())
    ).all()
    latest: dict[str, dict] = {}
    for name, quote in rows:
        latest.setdefault(
            name,
            {
                "provider": name,
                "cost_cents": quote.cost_cents,
                "valid_until": quote.quoted_on + timedelta(days=quote.valid_days),
            },
        )
    current = [quote for quote in latest.values() if quote["valid_until"] >= today]
    return sorted(current, key=lambda quote: (quote["cost_cents"], quote["provider"]))


def margin_setting(session: Session) -> BusinessSetting:
    margin = session.get(BusinessSetting, 1)
    if margin is None:
        raise MissingSettingError("The business_settings row is missing")
    return margin


def current_price_cents(
    session: Session, origin_id: int, destination_id: int, equipment: str, today: date
) -> int | None:
    """The price a client pays today for a route, or None when no quote is current."""
    margin = margin_setting(session)
    quotes = _current_quotes(session, (origin_id, destination_id, equipment), today)
    return price_with_margin(quotes[0]["cost_cents"], margin.margin_bps) if quotes else None


def get_quote(
    session: Session, viewer: Viewer, origin: str, destination: str, equipment: str, today: date
) -> dict[str, Any]:
    margin = margin_setting(session)
    origin_place = resolve_place(session, origin)
    destination_place = resolve_place(session, destination)
    equipment_code = resolve_code(session, EquipmentType, equipment)
    route = (origin_place.id, destination_place.id, equipment_code)
    equipment_label = session.scalar(
        select(EquipmentType.label).where(EquipmentType.code == equipment_code)
    )
    answer: dict[str, Any] = {
        "origin": origin_place.name,
        "destination": destination_place.name,
        "equipment": equipment_label,
    }
    quotes = _current_quotes(session, route, today)
    if not quotes:
        return {
            **answer,
            "available": False,
            "message": "There is no current price for this route. Ask the team to quote it.",
        }
    best = quotes[0]
    answer |= {
        "available": True,
        "price": pesos(price_with_margin(best["cost_cents"], margin.margin_bps)),
        "valid_until": best["valid_until"].isoformat(),
    }
    if viewer.is_team:
        answer |= {
            "provider": best["provider"],
            "provider_cost": pesos(best["cost_cents"]),
            "margin_percent": margin.margin_bps / 100,
            "other_current_quotes": [
                {
                    "provider": quote["provider"],
                    "cost": pesos(quote["cost_cents"]),
                    "valid_until": quote["valid_until"].isoformat(),
                }
                for quote in quotes[1:]
            ],
        }
    return answer
