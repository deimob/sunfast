"""Price quotes. The rule, in full:

    price = average(the N lowest current provider costs) / (1 - margin), rounded up to the peso

- A cost is current while `quoted_on + valid_days` has not passed (that last day still counts).
- Each provider counts once, with its most recent cost, and the equipment must match.
- N (`quote_sample_size`) and the margin come from `business_settings`.
- With fewer than N current costs there is no automatic price.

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
from services.price_terms import price_terms
from services.trips import pesos

BPS = 10_000
CENTS_PER_PESO = 100
NO_PRICE = "There is no automatic price for this route. Ask the team to quote it."


def price_from_costs(costs_cents: list[int], margin_bps: int) -> int:
    """average(costs) / (1 - margin), rounded up to a whole peso, in centavos (integer math)."""
    numerator = sum(costs_cents) * BPS
    denominator = len(costs_cents) * (BPS - margin_bps) * CENTS_PER_PESO
    return -(-numerator // denominator) * CENTS_PER_PESO


def settings(session: Session) -> BusinessSetting:
    row = session.get(BusinessSetting, 1)
    if row is None:
        raise MissingSettingError("The business_settings row is missing")
    return row


def current_quotes(
    session: Session, origin_id: int, destination_id: int, equipment: str, today: date
) -> list[dict]:
    """Each provider's most recent cost for the route, if still current; cheapest first."""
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


def current_price_cents(
    session: Session, origin_id: int, destination_id: int, equipment: str, today: date
) -> int | None:
    """The automatic price for a route today, or None when there are too few current costs."""
    rules = settings(session)
    quotes = current_quotes(session, origin_id, destination_id, equipment, today)
    if len(quotes) < rules.quote_sample_size:
        return None
    lowest = quotes[: rules.quote_sample_size]
    return price_from_costs([quote["cost_cents"] for quote in lowest], rules.margin_bps)


def _cost_line(quote: dict) -> dict[str, Any]:
    return {
        "provider": quote["provider"],
        "cost": pesos(quote["cost_cents"]),
        "valid_until": quote["valid_until"].isoformat(),
    }


def get_quote(
    session: Session, viewer: Viewer, origin: str, destination: str, equipment: str, today: date
) -> dict[str, Any]:
    rules = settings(session)
    origin_place = resolve_place(session, origin)
    destination_place = resolve_place(session, destination)
    equipment_code = resolve_code(session, EquipmentType, equipment)
    answer: dict[str, Any] = {
        "origin": origin_place.name,
        "destination": destination_place.name,
        "equipment": session.scalar(
            select(EquipmentType.label).where(EquipmentType.code == equipment_code)
        ),
        **price_terms(session),
    }
    quotes = current_quotes(session, origin_place.id, destination_place.id, equipment_code, today)
    if len(quotes) < rules.quote_sample_size:
        answer |= {"available": False, "message": NO_PRICE}
        if viewer.is_team:
            answer |= {"current_costs": len(quotes), "costs_needed": rules.quote_sample_size}
        return answer

    used = quotes[: rules.quote_sample_size]
    costs = [quote["cost_cents"] for quote in used]
    answer |= {
        "available": True,
        "price": pesos(price_from_costs(costs, rules.margin_bps)),
        # The price holds only while every cost behind it does.
        "valid_until": min(quote["valid_until"] for quote in used).isoformat(),
    }
    if viewer.is_team:
        answer |= {
            "costs_used": [_cost_line(quote) for quote in used],
            "average_cost": round(sum(costs) / len(costs) / CENTS_PER_PESO, 2),
            "margin_percent": rules.margin_bps / 100,
            "other_current_costs": [_cost_line(quote) for quote in quotes[len(used) :]],
        }
    return answer
