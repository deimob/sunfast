"""What each kind of user can read through the tools, over the real HTTP path."""

import json

import pytest
from oauth_flow import call_tool, data, token_for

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


def folios(result):
    return {trip["folio"] for trip in data(result)["trips"]}


def test_every_tool_is_listed_with_its_kind(client):
    token = token_for(client, CLIENT_ANA)
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
    )

    tools = response.json()["result"]["tools"]
    assert {tool["name"] for tool in tools} == {
        "hello",
        "list_trips",
        "get_trip",
        "get_quote",
        "request_transport",
    }
    read_only = {tool["name"] for tool in tools if tool["annotations"]["readOnlyHint"]}
    assert read_only == {"hello", "list_trips", "get_trip", "get_quote"}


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
        "price": 75000.0,
        "valid_until": "2026-12-16",
        "currency": "MXN",
        "prices_include_tax": False,
    }


def test_the_team_sees_how_a_quote_was_built(client, freeze):
    team = token_for(client, TEAM)

    quote = data(call_tool(client, team, "get_quote", origin="Guadalajara", destination="Ensenada",
                           equipment="Seco"))  # fmt: skip

    used = {line["provider"]: line["cost"] for line in quote["costs_used"]}
    assert used == {"Transportes Alfa": 64000.0, "Fletes Beta": 66000.0, "Carga Gamma": 68000.0}
    assert (quote["average_cost"], quote["margin_percent"]) == (66000.0, 12.0)
    assert [line["provider"] for line in quote["other_current_costs"]] == ["Línea Delta"]


def test_quotes_follow_the_calendar(client, freeze):
    ana = token_for(client, CLIENT_ANA)
    route = {"origin": "Guadalajara", "destination": "Ensenada", "equipment": "Seco"}

    freeze(2026, 12, 16)  # last day of the shortest-lived cost behind the price
    assert data(call_tool(client, ana, "get_quote", **route))["price"] == 75000.0
    freeze(2026, 12, 17)  # that cost expired: Delta's 90,000 now counts, rounded up to the peso
    assert data(call_tool(client, ana, "get_quote", **route))["price"] == 83334.0
    freeze(2026, 12, 21)  # a second cost expired: fewer than three are left
    assert data(call_tool(client, ana, "get_quote", **route))["available"] is False


@pytest.mark.parametrize(
    "route",
    [
        {"origin": "Monterrey", "destination": "Mérida", "equipment": "Seco"},  # no costs
        {"origin": "Culiacán", "destination": "Ensenada", "equipment": "Seco"},  # only two
        {"origin": "Hermosillo", "destination": "Tijuana", "equipment": "Seco"},  # only one
    ],
)
def test_without_three_current_costs_there_is_no_price(client, freeze, route):
    quote = data(call_tool(client, token_for(client, CLIENT_ANA), "get_quote", **route))

    assert quote["available"] is False
    assert "price" not in quote
    assert "automatic price" in quote["message"]


def test_the_team_is_told_how_many_costs_are_missing(client, freeze):
    quote = data(call_tool(client, token_for(client, TEAM), "get_quote", origin="Culiacán",
                           destination="Ensenada", equipment="Seco"))  # fmt: skip

    assert (quote["current_costs"], quote["costs_needed"]) == (2, 3)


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
