"""Route and tool inventory: only PUBLIC_ROUTES may be reached without an API key."""

import pytest
from starlette.testclient import TestClient

from core.auth import PUBLIC_PATHS
from core.config import MissingSettingError
from main import create_app
from services import accounts

PUBLIC_ROUTES = {
    "/health": "Liveness probe, returns a constant.",
}
AUTHENTICATED_ROUTES = {"/mcp"}
TOOLS = ["hello"]

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def app(sessions, monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "localhost:8020")
    return create_app()


def test_no_unlisted_routes(app):
    assert {route.path for route in app.routes} == set(PUBLIC_ROUTES) | AUTHENTICATED_ROUTES
    assert PUBLIC_PATHS == set(PUBLIC_ROUTES)


def test_no_unlisted_tools(app):
    from api.server import mcp

    assert [tool.name for tool in mcp._tool_manager.list_tools()] == TOOLS


@pytest.mark.parametrize(("host", "status"), [("localhost:8020", 200), ("evil.example", 421)])
def test_mcp_rejects_unknown_hosts(app, sessions, host, status):
    with sessions() as session:
        key = accounts.create_user(session, "client@example.com", "Client")
    headers = {**HEADERS, "Authorization": f"Bearer {key}"}
    with TestClient(app, base_url=f"http://{host}") as client:
        assert client.post("/mcp", json=INITIALIZE, headers=headers).status_code == status


def test_missing_allowed_hosts_is_an_error(sessions, monkeypatch):
    monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)
    with pytest.raises(MissingSettingError, match="MCP_ALLOWED_HOSTS"):
        create_app()
