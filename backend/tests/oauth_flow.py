"""Helpers that play the part of an MCP client (Claude) in tests."""

import base64
import hashlib
import secrets
from urllib.parse import parse_qs, urlparse

CALLBACK = "https://claude.ai/api/mcp/auth_callback"
INIT = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


def register(client, redirect_uri=CALLBACK, auth_method="client_secret_post"):
    response = client.post(
        "/register",
        json={
            "client_name": "Test app",
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": auth_method,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def pkce():
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def start(client, registered, challenge, state="xyz", redirect_uri=CALLBACK):
    """Open /authorize the way the client's browser would; returns the login page URL."""
    response = client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": registered["client_id"],
            "redirect_uri": redirect_uri,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        },
        follow_redirects=False,
    )
    assert response.status_code == 302, response.text
    return response.headers["location"]


def submit(client, login_url, email, code):
    request_id = parse_qs(urlparse(login_url).query)["request"][0]
    return client.post(
        "/login",
        data={"request": request_id, "email": email, "code": code},
        follow_redirects=False,
    )


def token_request(client, registered, **fields):
    data = {
        "client_id": registered["client_id"],
        "client_secret": registered.get("client_secret"),
        **fields,
    }
    return client.post("/token", data={k: v for k, v in data.items() if v is not None})


def sign_in(client, email, code, auth_method="client_secret_post"):
    """Run the whole flow and return the registered client and the token response."""
    registered = register(client, auth_method=auth_method)
    verifier, challenge = pkce()
    response = submit(client, start(client, registered, challenge), email, code)
    assert response.status_code == 303, response.text
    auth_code = parse_qs(urlparse(response.headers["location"]).query)["code"][0]
    tokens = token_request(
        client,
        registered,
        grant_type="authorization_code",
        code=auth_code,
        redirect_uri=CALLBACK,
        code_verifier=verifier,
    )
    assert tokens.status_code == 200, tokens.text
    return registered, tokens.json()


def call_mcp(client, access_token=None):
    headers = dict(MCP_HEADERS)
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    return client.post("/mcp", json=INIT, headers=headers)


def call_tool(client, access_token, name, **arguments):
    """Call an MCP tool over HTTP; returns the JSON-RPC result."""
    response = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
        headers={**MCP_HEADERS, "Authorization": f"Bearer {access_token}"},
    )
    assert response.status_code == 200, response.text
    return response.json()["result"]


def token_for(client, credentials):
    """Sign in with (email, code) and return the access token."""
    return sign_in(client, *credentials)[1]["access_token"]


def data(result):
    """The structured content of a tool result that must not be an error."""
    assert not result.get("isError"), result
    return result["structuredContent"]
