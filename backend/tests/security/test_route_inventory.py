"""Every HTTP route must be listed here with the reason it needs no authentication."""

import pytest
from starlette.testclient import TestClient

from core.config import MissingSettingError
from main import create_app

PUBLIC_ROUTES = {
    "/mcp": "Hello-world stage: only the `hello` tool, no data. Add auth before any real tool.",
    "/health": "Liveness probe, returns a constant.",
}
PUBLIC_TOOLS = ["hello"]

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
def app(monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "localhost:8020")
    return create_app()


def test_no_unlisted_routes(app):
    assert {route.path for route in app.routes} == set(PUBLIC_ROUTES)


def test_no_unlisted_tools_while_mcp_is_public(app):
    from api.server import mcp

    assert [tool.name for tool in mcp._tool_manager.list_tools()] == PUBLIC_TOOLS


@pytest.mark.parametrize(("host", "status"), [("localhost:8020", 200), ("evil.example", 421)])
def test_mcp_rejects_unknown_hosts(app, host, status):
    with TestClient(app, base_url=f"http://{host}") as client:
        assert client.post("/mcp", json=INITIALIZE, headers=HEADERS).status_code == status


def test_missing_allowed_hosts_is_an_error(monkeypatch):
    monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)
    with pytest.raises(MissingSettingError, match="MCP_ALLOWED_HOSTS"):
        create_app()
