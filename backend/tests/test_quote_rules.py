"""The pricing rule, one clause at a time, against the demo costs."""

from datetime import date

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from core.logistics_models import BusinessSetting, EquipmentType, Place, Provider, ProviderCost
from services import quotes
from services.access import AccessError, Viewer

TODAY = date(2026, 12, 5)
TEAM = Viewer(0, "team", None)
GDL_ENSENADA_DRY = ("Guadalajara", "Ensenada", "Seco")

pytestmark = pytest.mark.usefixtures("demo")


def price(session, route=GDL_ENSENADA_DRY, today=TODAY):
    answer = quotes.get_quote(session, TEAM, *route, today)
    return answer["price"] if answer["available"] else None


def test_a_provider_counts_once_with_its_latest_cost(sessions):
    # Alfa quoted 60,000 and then 64,000. If both counted, the average would be lower.
    with sessions() as session:
        assert price(session) == 75000.0


def test_a_provider_whose_latest_cost_expired_does_not_count(sessions):
    # Beta's older cost is still current, but its newest one (expired 1 December) replaces it.
    with sessions() as session:
        beta = session.scalar(select(Provider).where(Provider.name == "Fletes Beta"))
        route = (
            session.scalar(select(Place.id).where(Place.name.like("Guadalajara%"))),
            session.scalar(select(Place.id).where(Place.name.like("Ensenada%"))),
            session.scalar(select(EquipmentType.code).where(EquipmentType.label == "Seco")),
        )
        for quoted_on, cents, days in (
            (date(2026, 10, 1), 5_000_000, 90),
            (date(2026, 11, 29), 7_000_000, 2),
        ):
            session.add(
                ProviderCost(
                    provider_id=beta.id,
                    origin_id=route[0],
                    destination_id=route[1],
                    equipment=route[2],
                    quoted_on=quoted_on,
                    cost_cents=cents,
                    valid_days=days,
                )
            )
        session.commit()

        quote = quotes.get_quote(session, TEAM, *GDL_ENSENADA_DRY, TODAY)

        assert "Fletes Beta" not in {line["provider"] for line in quote["costs_used"]}
        assert quote["price"] == 84091.0  # avg(64,000; 68,000; 90,000) / 0.88


def test_a_quote_says_its_currency_and_tax_basis(sessions):
    with sessions() as session:
        quote = quotes.get_quote(session, Viewer(1, "client", 1), *GDL_ENSENADA_DRY, TODAY)

        assert (quote["currency"], quote["prices_include_tax"]) == ("MXN", False)


def test_equipment_must_match(sessions):
    # Hermosillo to Tijuana: the dry-equipment cost (30,000) must not enter the refrigerated price.
    with sessions() as session:
        assert price(session, ("Hermosillo", "Tijuana", "Refrigerado")) == 50000.0
        assert price(session, ("Hermosillo", "Tijuana", "Seco")) is None


def test_a_cost_is_current_through_its_last_day(sessions):
    with sessions() as session:
        carga_gamma_last_day = date(2026, 12, 16)
        assert price(session, today=carga_gamma_last_day) == 75000.0
        assert price(session, today=date(2026, 12, 17)) == 83334.0


def test_only_the_lowest_costs_count(sessions):
    # Delta's 90,000 is a fourth cost on 5 December and does not move the price.
    with sessions() as session:
        quote = quotes.get_quote(session, TEAM, *GDL_ENSENADA_DRY, TODAY)
        assert "Línea Delta" not in {line["provider"] for line in quote["costs_used"]}
        assert quote["price"] == 75000.0


def test_the_margin_is_a_setting(sessions):
    with sessions() as session:
        session.get(BusinessSetting, 1).margin_bps = 2000
        session.commit()

        assert price(session) == 82500.0  # 66,000 / 0.8


def test_the_number_of_costs_is_a_setting(sessions):
    with sessions() as session:
        session.get(BusinessSetting, 1).quote_sample_size = 2
        session.commit()

        assert price(session) == 73864.0  # 65,000 / 0.88 = 73,863.6, rounded up
        # 39,500 / 0.88 = 44,886.4, rounded up
        assert price(session, ("Culiacán", "Ensenada", "Seco")) == 44887.0


def test_with_the_number_raised_prices_disappear(sessions):
    with sessions() as session:
        session.get(BusinessSetting, 1).quote_sample_size = 5
        session.commit()

        assert price(session) is None


@pytest.mark.parametrize("column, value", [("margin_bps", 10_000), ("margin_bps", -1),
                                           ("quote_sample_size", 0)])  # fmt: skip
def test_the_database_refuses_nonsense_settings(sessions, column, value):
    with sessions() as session, pytest.raises(IntegrityError):
        session.execute(text(f"UPDATE business_settings SET {column} = {value}"))
        session.commit()


def test_ambiguous_places_are_refused(sessions):
    with sessions() as session, pytest.raises(AccessError):
        quotes.get_quote(session, TEAM, "a", "Ensenada", "Seco", TODAY)


def test_the_demo_has_the_places_and_equipment_these_tests_use(sessions):
    with sessions() as session:
        assert len(session.scalars(select(Place)).all()) == 8
        assert len(session.scalars(select(EquipmentType)).all()) == 2
