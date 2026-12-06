"""Requesting a trip through the tool: who may, what it creates and what it refuses."""

import pytest
from oauth_flow import call_tool, data, token_for
from sqlalchemy import func, select

from core.logistics_models import Trip, TripCost
from core.models import User

ANA = ("ana@uno.example", "UNO-DEMO-2026")
BETO = ("beto@dos.example", "DOS-DEMO-2026")
TEAM = ("ops@equipo.example", "EQUIPO-DEMO-2026")
REQUEST = {
    "origin": "Hermosillo",
    "destination": "Tijuana",
    "equipment": "Refrigerado",
    "product": "Uva de mesa",
    "load_date": "2026-12-10",
}
INTERNAL_WORDS = ["provider", "cost", "margin", "internal", "gross"]

pytestmark = pytest.mark.usefixtures("demo", "freeze")


def trip_count(sessions):
    with sessions() as session:
        return session.scalar(select(func.count()).select_from(Trip))


def test_a_client_request_creates_a_trip_at_once(client, sessions):
    ana = token_for(client, ANA)

    answer = data(call_tool(client, ana, "request_transport", **REQUEST))

    trip = answer["trip"]
    assert answer["created"] is True
    assert (trip["folio"], trip["status"], trip["price"]) == ("20432", "Por confirmar", 50000.0)
    assert (trip["origin"], trip["destination"], trip["equipment"]) == (
        "Hermosillo, Son.",
        "Tijuana, B.C.",
        "Refrigerado",
    )
    assert (trip["load_date"], trip["delivery_date"], trip["unit"]) == ("2026-12-10", None, None)
    with sessions() as session:
        row = session.scalar(select(Trip).where(Trip.folio == "20432"))
        ana_id = session.scalar(select(User.id).where(User.email == ANA[0]))
        assert (row.requested_by_id, row.created_at is not None) == (ana_id, True)
        assert session.get(TripCost, row.id) is None  # no provider assigned yet


def test_the_new_trip_belongs_to_the_clients_company_only(client):
    ana, beto = token_for(client, ANA), token_for(client, BETO)
    call_tool(client, ana, "request_transport", **REQUEST)

    assert "20432" in {t["folio"] for t in data(call_tool(client, ana, "list_trips"))["trips"]}
    assert "20432" not in {t["folio"] for t in data(call_tool(client, beto, "list_trips"))["trips"]}


def test_the_answer_to_a_client_has_no_internal_data(client):
    answer = call_tool(client, token_for(client, ANA), "request_transport", **REQUEST)

    text = str(answer).lower()
    assert not any(word in text for word in INTERNAL_WORDS)


def test_asking_twice_does_not_create_a_second_trip(client, sessions):
    ana = token_for(client, ANA)
    first = data(call_tool(client, ana, "request_transport", **REQUEST))
    before = trip_count(sessions)

    repeated = {**REQUEST, "product": " uva  de MESA"}
    again = data(call_tool(client, ana, "request_transport", **repeated))

    assert again["created"] is False
    assert again["trip"]["folio"] == first["trip"]["folio"]
    assert trip_count(sessions) == before


def test_different_requests_get_consecutive_folios(client):
    ana = token_for(client, ANA)

    one = data(call_tool(client, ana, "request_transport", **REQUEST))
    later = {**REQUEST, "load_date": "2026-12-11"}
    two = data(call_tool(client, ana, "request_transport", **later))

    assert (one["trip"]["folio"], two["trip"]["folio"]) == ("20432", "20433")


def test_a_route_without_a_current_price_cannot_be_requested(client, sessions):
    before = trip_count(sessions)
    route = {**REQUEST, "origin": "Monterrey", "destination": "Mérida", "equipment": "Seco"}

    result = call_tool(client, token_for(client, ANA), "request_transport", **route)

    assert result["isError"]
    assert "no automatic price" in result["content"][0]["text"]
    assert trip_count(sessions) == before


@pytest.mark.parametrize(
    "bad",
    [
        {"load_date": "next friday"},
        {"load_date": "2026-13-45"},
        {"load_date": "2026-12-04"},
        {"load_date": "2020-01-01"},
        {"product": "   "},
        {"product": "x" * 201},
        {"destination": "Hermosillo"},
        {"origin": "Atlantis"},
        {"equipment": "Plataforma"},
    ],
)
def test_bad_input_is_explained_and_creates_nothing(client, sessions, bad):
    before = trip_count(sessions)

    result = call_tool(client, token_for(client, ANA), "request_transport", **{**REQUEST, **bad})

    assert result["isError"]
    assert trip_count(sessions) == before


def test_a_load_date_of_today_is_accepted(client):
    answer = data(
        call_tool(
            client,
            token_for(client, ANA),
            "request_transport",
            **{**REQUEST, "load_date": "2026-12-05"},
        )
    )

    assert answer["created"] is True


def test_a_client_cannot_request_for_another_company(client, sessions):
    before = trip_count(sessions)
    ana = token_for(client, ANA)

    other = call_tool(client, ana, "request_transport", company="Empaques Demo Dos", **REQUEST)
    own = call_tool(client, ana, "request_transport", company="agricola demo uno", **REQUEST)

    assert other["isError"]
    assert data(own)["created"] is True
    assert trip_count(sessions) == before + 1


def test_the_team_must_say_which_company_and_then_creates_for_it(client):
    team, beto = token_for(client, TEAM), token_for(client, BETO)

    without = call_tool(client, team, "request_transport", **REQUEST)
    with_company = call_tool(client, team, "request_transport", company="Demo Dos", **REQUEST)

    assert without["isError"]
    assert data(with_company)["trip"]["company"] == "Empaques Demo Dos"
    assert "20432" in {t["folio"] for t in data(call_tool(client, beto, "list_trips"))["trips"]}


def test_a_blocked_user_cannot_request(client, sessions):
    from services import accounts

    ana = token_for(client, ANA)
    with sessions() as session:
        accounts.set_active(session, ANA[0], False)

    response = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "request_transport", "arguments": REQUEST},
        },
        headers={"Accept": "application/json", "Authorization": f"Bearer {ana}"},
    )

    assert response.status_code == 401
    assert trip_count(sessions) == 6
