import json
from urllib.parse import parse_qs, urlparse

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from conftest import ALEMBIC_INI, CODE, EMAIL, HOST
from oauth_flow import (
    CALLBACK,
    call_mcp,
    pkce,
    register,
    sign_in,
    start,
    submit,
    token_request,
)
from sqlalchemy import text

from cli.users import main as users_cli
from core import logistics_models  # noqa: F401
from core.config import MissingSettingError
from core.models import Base, SecuritySetting
from main import create_app
from services import accounts

pytestmark = pytest.mark.usefixtures("user")


def test_discovery_points_clients_to_the_flow(client):
    resource = client.get("/.well-known/oauth-protected-resource/mcp").json()
    server = client.get("/.well-known/oauth-authorization-server").json()

    assert resource["authorization_servers"] == [f"http://{HOST}"]
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["registration_endpoint"].endswith("/register")


def test_unauthenticated_mcp_tells_the_client_where_to_sign_in(client):
    response = call_mcp(client)

    assert response.status_code == 401
    assert "oauth-protected-resource" in response.headers["WWW-Authenticate"]


@pytest.mark.parametrize("auth_method", ["client_secret_post", "none"])
def test_client_runs_the_whole_flow_alone(client, auth_method):
    _, tokens = sign_in(client, EMAIL, CODE, auth_method)

    assert call_mcp(client, tokens["access_token"]).status_code == 200


def test_state_comes_back_to_the_client(client):
    registered = register(client)
    _, challenge = pkce()
    response = submit(client, start(client, registered, challenge, state="abc"), EMAIL, CODE)

    query = parse_qs(urlparse(response.headers["location"]).query)
    assert response.headers["location"].startswith(CALLBACK)
    assert query["state"] == ["abc"]


@pytest.mark.parametrize(
    ("email", "code"), [(EMAIL, "wrong-code-123"), ("nobody@example.com", CODE), (EMAIL, "x" * 500)]
)
def test_wrong_credentials_get_the_same_answer(client, email, code):
    registered = register(client)
    response = submit(client, start(client, registered, pkce()[1]), email, code)

    assert response.status_code == 401
    assert "Wrong email or code." in response.text
    assert "location" not in response.headers


def test_email_is_matched_ignoring_case_and_spaces(client):
    registered = register(client)
    response = submit(client, start(client, registered, pkce()[1]), f"  {EMAIL.upper()} ", CODE)

    assert response.status_code == 303


def test_pkce_verifier_is_checked(client):
    registered = register(client)
    _, challenge = pkce()
    redirect = submit(client, start(client, registered, challenge), EMAIL, CODE).headers["location"]
    code = parse_qs(urlparse(redirect).query)["code"][0]

    response = token_request(
        client,
        registered,
        grant_type="authorization_code",
        code=code,
        redirect_uri=CALLBACK,
        code_verifier=pkce()[0],
    )

    assert response.status_code == 400


def test_authorization_code_works_once(client):
    registered = register(client)
    verifier, challenge = pkce()
    redirect = submit(client, start(client, registered, challenge), EMAIL, CODE).headers["location"]
    fields = {
        "grant_type": "authorization_code",
        "code": parse_qs(urlparse(redirect).query)["code"][0],
        "redirect_uri": CALLBACK,
        "code_verifier": verifier,
    }

    assert token_request(client, registered, **fields).status_code == 200
    assert token_request(client, registered, **fields).status_code == 400


def test_another_client_cannot_spend_the_code(client):
    registered, other = register(client), register(client)
    verifier, challenge = pkce()
    redirect = submit(client, start(client, registered, challenge), EMAIL, CODE).headers["location"]

    response = token_request(
        client,
        other,
        grant_type="authorization_code",
        code=parse_qs(urlparse(redirect).query)["code"][0],
        redirect_uri=CALLBACK,
        code_verifier=verifier,
    )

    assert response.status_code == 400


def test_unregistered_redirect_uri_never_reaches_the_login_page(client):
    registered = register(client)
    response = client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": registered["client_id"],
            "redirect_uri": "https://evil.example/steal",
            "code_challenge": pkce()[1],
            "code_challenge_method": "S256",
        },
        follow_redirects=False,
    )

    assert response.status_code == 400
    assert "location" not in response.headers


def test_authorize_without_pkce_is_refused(client):
    registered = register(client)
    response = client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": registered["client_id"],
            "redirect_uri": CALLBACK,
        },
        follow_redirects=False,
    )

    assert "/login" not in response.headers.get("location", "")


def test_refresh_rotates_the_pair(client):
    registered, tokens = sign_in(client, EMAIL, CODE)

    response = token_request(
        client, registered, grant_type="refresh_token", refresh_token=tokens["refresh_token"]
    )
    new = response.json()

    assert response.status_code == 200
    assert call_mcp(client, tokens["access_token"]).status_code == 401
    assert call_mcp(client, new["access_token"]).status_code == 200
    reuse = token_request(
        client, registered, grant_type="refresh_token", refresh_token=tokens["refresh_token"]
    )
    assert reuse.status_code == 400


def test_revoking_ends_the_session(client):
    registered, tokens = sign_in(client, EMAIL, CODE)

    client.post("/revoke", data={**registered, "token": tokens["access_token"]})

    assert call_mcp(client, tokens["access_token"]).status_code == 401


def test_public_client_can_revoke_with_an_empty_secret(client):
    registered, tokens = sign_in(client, EMAIL, CODE, "none")

    response = client.post(
        "/revoke",
        data={"token": tokens["access_token"], "client_id": registered["client_id"],
              "client_secret": ""},
    )

    assert response.status_code == 200
    assert call_mcp(client, tokens["access_token"]).status_code == 401


def test_disabled_user_loses_access_at_once(client, sessions):
    _, tokens = sign_in(client, EMAIL, CODE)
    with sessions() as session:
        accounts.set_active(session, EMAIL, False)

    assert call_mcp(client, tokens["access_token"]).status_code == 401
    registered = register(client)
    assert submit(client, start(client, registered, pkce()[1]), EMAIL, CODE).status_code == 401

    with sessions() as session:
        accounts.set_active(session, EMAIL, True)
    assert sign_in(client, EMAIL, CODE)[1]["access_token"]


def test_company_can_be_added_once_and_then_gets_users(sessions):
    with sessions() as session:
        accounts.add_company(session, "  Tomates   Internacionales ")
        with pytest.raises(accounts.AccountError):
            accounts.add_company(session, "Tomates Internacionales")
        with pytest.raises(accounts.AccountError):
            accounts.add_company(session, "   ")
        code = accounts.create_user(
            session, "new@tomates.example", "Nora", "client", "Tomates Internacionales"
        )
    assert code


def test_new_code_kills_old_sessions_and_old_code(client, sessions):
    _, tokens = sign_in(client, EMAIL, CODE)
    with sessions() as session:
        new_code = accounts.reset_code(session, EMAIL)

    assert call_mcp(client, tokens["access_token"]).status_code == 401
    registered = register(client)
    assert submit(client, start(client, registered, pkce()[1]), EMAIL, CODE).status_code == 401
    assert sign_in(client, EMAIL, new_code)[1]["access_token"]


def test_too_many_failures_lock_the_email_even_for_the_right_code(client, sessions):
    with sessions() as session:
        limit = session.get(SecuritySetting, 1).login_max_failures
    registered = register(client)
    login_url = start(client, registered, pkce()[1])
    for _ in range(limit):
        assert submit(client, login_url, EMAIL, "wrong-code-123").status_code == 401

    response = submit(client, login_url, EMAIL, CODE)

    assert response.status_code == 429
    assert "location" not in response.headers


def test_expired_login_link_is_refused(client, sessions):
    registered = register(client)
    login_url = start(client, registered, pkce()[1])
    with sessions() as session:
        session.execute(text("UPDATE auth_requests SET expires_at = '2000-01-01 00:00:00'"))
        session.commit()

    assert client.get(login_url).status_code == 400
    assert submit(client, login_url, EMAIL, CODE).status_code == 400


def test_login_page_escapes_client_names_and_sets_security_headers(client):
    response = client.post(
        "/register",
        json={
            "client_name": "<script>alert(1)</script>",
            "redirect_uris": [CALLBACK],
            "token_endpoint_auth_method": "none",
        },
    )
    page = client.get(start(client, response.json(), pkce()[1]))

    assert "<script>" not in page.text
    assert "&lt;script&gt;" in page.text
    assert "claude.ai" in page.text
    assert page.headers["X-Frame-Options"] == "DENY"
    assert page.headers["Cache-Control"] == "no-store"


def test_secrets_are_not_stored_in_the_clear(client, sessions):
    _, tokens = sign_in(client, EMAIL, CODE)
    with sessions() as session:
        dump = json.dumps([list(row) for row in session.execute(text(
            "SELECT token_hash FROM oauth_tokens UNION ALL SELECT code_hash FROM users"
            " UNION ALL SELECT code_hash FROM auth_codes"
        ))], default=str)

    for secret in (tokens["access_token"], tokens["refresh_token"], CODE):
        assert secret not in dump


def test_cli_creates_lists_and_reports_errors(sessions, capsys):
    assert users_cli(
        ["create", "new@example.com", "New", "--role", "team", "--code", "another-code-123"]
    ) == 0
    assert users_cli(["create", "other@example.com", "Other", "--role", "team"]) == 0
    generated = capsys.readouterr().out.split()[-1]
    assert users_cli(["list"]) == 0
    listing = capsys.readouterr().out
    assert "new@example.com" in listing
    assert "another-code-123" not in listing
    assert generated not in listing
    assert users_cli(["disable", "nobody@example.com"]) == 1
    short = ["create", "short@example.com", "Short", "--role", "team", "--code", "abc"]
    assert users_cli(short) == 1


def test_migrations_match_models_and_have_one_head(sessions):
    assert len(ScriptDirectory.from_config(Config(ALEMBIC_INI)).get_heads()) == 1
    with sessions.kw["bind"].connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_missing_settings_row_is_an_error(sessions):
    with sessions() as session:
        session.execute(text("DELETE FROM security_settings"))
        session.commit()
        with pytest.raises(MissingSettingError, match="security_settings"):
            accounts.get_settings(session)


@pytest.mark.parametrize("name", ["DATABASE_URL", "PUBLIC_URL"])
def test_missing_deployment_settings_are_errors(monkeypatch, name):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", HOST)
    monkeypatch.setenv("PUBLIC_URL", f"http://{HOST}")
    monkeypatch.delenv(name, raising=False)
    with pytest.raises(MissingSettingError, match=name):
        create_app()
