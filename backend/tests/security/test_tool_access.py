"""What each kind of user can read through the tools, over the real HTTP path."""

import json
from datetime import UTC, datetime

import pytest
from oauth_flow import call_tool, sign_in

CLIENT_ANA = ("ana@uno.example", "UNO-DEMO-2026")
CLIENT_BETO = ("beto@dos.example", "DOS-DEMO-2026")
TEAM = ("ops@equipo.example", "EQUIPO-DEMO-2026")
ANA_FOLIOS = {"20418", "20402", "20425", "20390"}
BETO_FOLIOS = {"20431", "20377"}
INTERNAL_WORDS = [
    "provider", "cost", "margin", "internal", "gross",
    "Transportes", "Fletes", "Carga Gamma", "Línea Delta", "fp.pdf", "pp.pdf",
]  # fmt: skip

pytestmark = pytest.mark.usefixtures("demo")


@pytest.fixture
def freeze(monkeypatch):
    def set_date(year, month, day):
        moment = datetime(year, month, day, 12, tzinfo=UTC)
        monkeypatch.setattr("api.trip_tools.utcnow", lambda: moment)

    set_date(2026, 12, 5)
    return set_date


def token_for(client, credentials):
    return sign_in(client, *credentials)[1]["access_token"]


def data(result):
    assert not result.get("isError"), result
    return result["structuredContent"]


def folios(result):
    return {trip["folio"] for trip in data(result)["trips"]}


def test_every_tool_is_read_only(client):
    token = token_for(client, CLIENT_ANA)
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
    )

    tools = response.json()["result"]["tools"]
    assert {tool["name"] for tool in tools} == {"hello", "list_trips", "get_trip", "get_quote"}
    assert all(tool["annotations"]["readOnlyHint"] for tool in tools)


def test_each_client_sees_only_its_own_company(client):
    ana, beto = token_for(client, CLIENT_ANA), token_for(client, CLIENT_BETO)

    assert folios(call_tool(client, ana, "list_trips")) == ANA_FOLIOS
    assert folios(call_tool(client, beto, "list_trips")) == BETO_FOLIOS


def test_the_team_sees_every_company(client):
    result = call_tool(client, token_for(client, TEAM), "list_trips")

    assert folios(result) == ANA_FOLIOS | BETO_FOLIOS
    assert {trip["company"] for trip in data(result)["trips"]} == {
        "Agrícola Demo Uno",
        "Empaques Demo Dos",
    }


def test_status_filter_accepts_the_label(client):
    ana = token_for(client, CLIENT_ANA)

    result = call_tool(client, ana, "list_trips", status="en transito")

    assert folios(result) == {"20418"}


def test_a_client_cannot_ask_for_another_company(client):
    ana = token_for(client, CLIENT_ANA)

    other = call_tool(client, ana, "list_trips", company="Empaques Demo Dos")
    own = call_tool(client, ana, "list_trips", company="agricola demo uno")

    assert other["isError"]
    assert folios(own) == ANA_FOLIOS


def test_another_companys_trip_looks_like_one_that_does_not_exist(client):
    ana = token_for(client, CLIENT_ANA)

    foreign = call_tool(client, ana, "get_trip", folio="20431")
    missing = call_tool(client, ana, "get_trip", folio="99999")

    assert foreign["isError"] and missing["isError"]
    assert foreign["content"][0]["text"].replace("20431", "X") == (
        missing["content"][0]["text"].replace("99999", "X")
    )


def test_clients_never_see_internal_data_anywhere(client, freeze):
    ana = token_for(client, CLIENT_ANA)
    answers = [call_tool(client, ana, "list_trips")]
    answers += [call_tool(client, ana, "get_trip", folio=folio) for folio in sorted(ANA_FOLIOS)]
    answers.append(call_tool(client, ana, "get_quote", origin="Guadalajara", destination="Ensenada",
                             equipment="Seco"))  # fmt: skip
    text = json.dumps(answers, ensure_ascii=False)

    for word in INTERNAL_WORDS:
        assert word not in text, word
    for secret in ("64000", "41000", "66000", "58000", "33000"):
        assert secret not in text


def test_a_client_sees_only_public_documents(client):
    ana = token_for(client, CLIENT_ANA)

    trip = data(call_tool(client, ana, "get_trip", folio="20402"))

    assert [doc["name"] for doc in trip["documents"]] == [
        "01 Orden de servicio.pdf",
        "03 Carta porte.pdf",
        "05 Evidencia de entrega.jpg",
        "06 Factura A-3107.pdf",
    ]
    assert trip["invoice"] == "A-3107"


def test_the_team_sees_costs_and_internal_documents(client):
    trip = data(call_tool(client, token_for(client, TEAM), "get_trip", folio="20418"))

    assert (trip["provider"], trip["provider_cost"], trip["gross_margin"]) == (
        "Transportes Alfa",
        64000.0,
        11000.0,
    )
    internal = [doc["name"] for doc in trip["documents"] if doc["internal"]]
    assert internal == ["Factura del proveedor.pdf"]


def test_a_client_quote_has_only_a_price(client, freeze):
    ana = token_for(client, CLIENT_ANA)

    quote = data(call_tool(client, ana, "get_quote", origin="guadalajara", destination="Ensenada",
                           equipment="seco"))  # fmt: skip

    assert quote == {
        "origin": "Guadalajara, Jal.",
        "destination": "Ensenada, B.C.",
        "equipment": "Seco",
        "available": True,
        "price": 71680.0,
        "valid_until": "2026-12-20",
    }


def test_the_team_sees_how_a_quote_was_built(client, freeze):
    team = token_for(client, TEAM)

    quote = data(call_tool(client, team, "get_quote", origin="Guadalajara", destination="Ensenada",
                           equipment="Seco"))  # fmt: skip

    assert (quote["provider"], quote["provider_cost"], quote["margin_percent"]) == (
        "Transportes Alfa",
        64000.0,
        12.0,
    )
    others = {item["provider"]: item["cost"] for item in quote["other_current_quotes"]}
    assert others == {"Fletes Beta": 66000.0, "Carga Gamma": 68000.0, "Línea Delta": 90000.0}


def test_quotes_follow_the_calendar(client, freeze):
    ana = token_for(client, CLIENT_ANA)
    route = {"origin": "Guadalajara", "destination": "Ensenada", "equipment": "Seco"}

    freeze(2026, 12, 20)  # last day of the cheapest quote
    assert data(call_tool(client, ana, "get_quote", **route))["price"] == 71680.0
    freeze(2026, 12, 21)  # it expired; the next cheapest takes over
    assert data(call_tool(client, ana, "get_quote", **route))["price"] == 73920.0
    freeze(2027, 3, 1)  # everything expired
    assert data(call_tool(client, ana, "get_quote", **route))["available"] is False


def test_a_route_nobody_quoted_has_no_price(client, freeze):
    quote = data(call_tool(client, token_for(client, CLIENT_ANA), "get_quote", origin="Monterrey",
                           destination="Mérida", equipment="Seco"))  # fmt: skip

    assert quote["available"] is False
    assert "price" not in quote


@pytest.mark.parametrize(
    "route",
    [
        {"origin": "a", "destination": "Ensenada", "equipment": "Seco"},
        {"origin": "Atlantis", "destination": "Ensenada", "equipment": "Seco"},
        {"origin": "Guadalajara", "destination": "Ensenada", "equipment": "Plataforma"},
    ],
)
def test_unclear_places_and_equipment_are_explained(client, route):
    result = call_tool(client, token_for(client, CLIENT_ANA), "get_quote", **route)

    assert result["isError"]


def test_a_blocked_user_cannot_use_tools_with_an_old_token(client, sessions):
    from services import accounts

    token = token_for(client, CLIENT_ANA)
    with sessions() as session:
        accounts.set_active(session, CLIENT_ANA[0], False)

    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401
