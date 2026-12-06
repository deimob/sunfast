"""Route and tool inventory: only PUBLIC_ROUTES may be reached without an access token."""

import pytest
from conftest import CODE, EMAIL, HOST
from oauth_flow import INIT, MCP_HEADERS, call_mcp, sign_in

from api.server import build_server

PUBLIC_ROUTES = {
    "/health": "Liveness probe, returns a constant.",
    "/login": "Sign-in page of the OAuth flow; needs a pending request id and a valid code.",
    "/authorize": "OAuth: validates client, redirect URI and PKCE, then redirects to /login.",
    "/token": "OAuth: needs a one-time code plus PKCE verifier, or a refresh token.",
    "/register": "OAuth dynamic registration; a client gets no access without a user sign-in.",
    "/revoke": "OAuth: only acts on a token the caller already holds.",
    "/api/webhooks/gmail": "Pub/Sub push; refused without the shared GMAIL_WEBHOOK_TOKEN.",
    "/.well-known/oauth-authorization-server": "OAuth discovery metadata, constant.",
    "/.well-known/oauth-protected-resource/mcp": "OAuth discovery metadata, constant.",
}
AUTHENTICATED_ROUTES = {"/mcp"}
TOOLS = ["get_quote", "get_trip", "hello", "list_trips", "request_transport"]
# The only tool that creates anything: a pending trip. Nothing may send, approve or delete.
CREATING_TOOLS = {"request_transport"}


def test_no_unlisted_routes(app):
    assert {route.path for route in app.routes} == set(PUBLIC_ROUTES) | AUTHENTICATED_ROUTES


def test_no_unlisted_tools_and_only_one_creates_anything(sessions):
    tools = build_server(sessions=sessions)._tool_manager.list_tools()

    assert sorted(tool.name for tool in tools) == TOOLS
    assert {tool.name for tool in tools if not tool.annotations.read_only_hint} == CREATING_TOOLS
    assert not any(tool.annotations.destructive_hint for tool in tools)


def test_mcp_needs_a_token(client):
    assert call_mcp(client).status_code == 401


@pytest.mark.parametrize(("host", "status"), [(HOST, 200), ("evil.example", 421)])
def test_mcp_rejects_unknown_hosts(client, user, host, status):
    _, tokens = sign_in(client, EMAIL, CODE)
    headers = {**MCP_HEADERS, "Authorization": f"Bearer {tokens['access_token']}", "Host": host}

    assert client.post("/mcp", json=INIT, headers=headers).status_code == status


def test_missing_allowed_hosts_is_an_error(sessions, monkeypatch):
    from core.config import MissingSettingError
    from main import create_app

    monkeypatch.setenv("PUBLIC_URL", f"http://{HOST}")
    monkeypatch.setenv("GMAIL_WEBHOOK_TOKEN", "test-webhook-token")
    monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)
    with pytest.raises(MissingSettingError, match="MCP_ALLOWED_HOSTS"):
        create_app()
