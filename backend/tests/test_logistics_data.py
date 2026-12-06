import json
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from core.logistics_models import (
    BusinessSetting,
    Place,
    Provider,
    ProviderCost,
    Trip,
    TripCost,
    TripDocument,
)
from core.models import Company, User
from services import seed

DEMO = Path(__file__).resolve().parents[1] / "seed" / "demo.json"


@pytest.fixture
def data():
    return json.loads(DEMO.read_text(encoding="utf-8"))


@pytest.fixture
def loaded(sessions, data):
    with sessions() as session:
        return seed.load(session, data)


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def test_the_demo_file_loads_completely(sessions, loaded):
    assert loaded == {"users": 3, "trips": 6, "provider_costs": 12}
    with sessions() as session:
        assert count(session, Company) == 2
        assert count(session, Provider) == 5
        assert count(session, Place) == 8
        assert count(session, TripCost) == 5
        assert count(session, TripDocument) == 12
        assert session.get(BusinessSetting, 1).margin_bps == 1200


def test_a_trip_keeps_client_and_internal_data_apart(sessions, loaded):
    with sessions() as session:
        trip = session.scalar(select(Trip).where(Trip.folio == "20418"))
        cost = session.get(TripCost, trip.id)

        assert (trip.client_price_cents, cost.cost_cents) == (7_500_000, 6_400_000)
        assert (trip.status, trip.equipment, trip.unit) == ("in_transit", "dry", "T-114")
        assert session.get(Provider, cost.provider_id).name == "Transportes Alfa"
        internal = session.scalars(
            select(TripDocument.name).where(TripDocument.trip_id == trip.id, TripDocument.internal)
        ).all()
        assert internal == ["Factura del proveedor.pdf"]


def test_a_trip_not_yet_assigned_has_no_provider_cost(sessions, loaded):
    with sessions() as session:
        trip = session.scalar(select(Trip).where(Trip.folio == "20425"))

        assert session.get(TripCost, trip.id) is None
        assert (trip.delivery_date, trip.unit, trip.status) == (None, None, "to_confirm")


def test_users_get_their_role_and_company(sessions, loaded):
    with sessions() as session:
        ana = session.scalar(select(User).where(User.email == "ana@uno.example"))
        ops = session.scalar(select(User).where(User.email == "ops@equipo.example"))

        company = session.get(Company, ana.company_id)

        assert (ana.role, company.name) == ("client", "Agrícola Demo Uno")
        assert (ops.role, ops.company_id) == ("team", None)


def test_loading_twice_changes_nothing(sessions, data, loaded):
    with sessions() as session:
        session.execute(text("UPDATE trips SET product = 'edited' WHERE folio = '20418'"))
        session.commit()

        assert seed.load(session, data) == {"users": 0, "trips": 0, "provider_costs": 0}
        assert session.scalar(select(Trip.product).where(Trip.folio == "20418")) == "edited"


def test_an_unknown_status_is_an_error(sessions, data):
    data["viajes"][0]["estado"] = "Perdido"
    with sessions() as session, pytest.raises(seed.SeedError, match="Perdido"):
        seed.load(session, data)


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO users (email, name, code_hash, role, is_active, created_at)"
        " VALUES ('a@x.example', 'A', 'h', 'client', 1, '2026-01-01')",
        "INSERT INTO users (email, name, code_hash, role, company_id, is_active, created_at)"
        " VALUES ('b@x.example', 'B', 'h', 'team', 1, 1, '2026-01-01')",
        "UPDATE trips SET destination_id = origin_id WHERE folio = '20418'",
        "UPDATE trips SET delivery_date = '2000-01-01' WHERE folio = '20418'",
        "UPDATE trips SET company_id = 999 WHERE folio = '20418'",
        "UPDATE trips SET status = 'lost' WHERE folio = '20418'",
        "UPDATE provider_costs SET valid_days = 0",
        "INSERT INTO trip_documents (trip_id, name, url, internal)"
        " SELECT trip_id, name, 'u', 0 FROM trip_documents LIMIT 1",
    ],
)
def test_the_database_refuses_inconsistent_rows(sessions, loaded, statement):
    with sessions() as session, pytest.raises(IntegrityError):
        session.execute(text(statement))
        session.commit()


def test_duplicate_quotes_are_refused(sessions, loaded):
    with sessions() as session, pytest.raises(IntegrityError):
        session.execute(
            text(
                "INSERT INTO provider_costs (provider_id, origin_id, destination_id, equipment,"
                " cost_cents, quoted_on, valid_days) SELECT provider_id, origin_id, destination_id,"
                " equipment, 1, quoted_on, 1 FROM provider_costs LIMIT 1"
            )
        )
        session.commit()
    with sessions() as session:
        assert count(session, ProviderCost) == 12
