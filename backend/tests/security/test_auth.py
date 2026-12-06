import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from conftest import ALEMBIC_INI
from sqlalchemy import text
from starlette.testclient import TestClient

from cli.users import main as users_cli
from core.config import MissingSettingError
from core.models import Base
from main import create_app
from services import accounts

HOST = "localhost:8020"
EMAIL = "client@example.com"
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}


@pytest.fixture
def key(sessions):
    with sessions() as session:
        return accounts.create_user(session, f"  {EMAIL.upper()} ", "Client")


@pytest.fixture
def client(sessions, monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", HOST)
    with TestClient(create_app(), base_url=f"http://{HOST}") as test_client:
        yield test_client


def call(client, authorization=None):
    headers = {"Accept": "application/json, text/event-stream"}
    if authorization is not None:
        headers["Authorization"] = authorization
    return client.post("/mcp", json=PING, headers=headers)


def test_valid_key_gets_in(client, key):
    assert call(client, f"Bearer {key}").status_code == 200


@pytest.mark.parametrize("authorization", [None, "", "Bearer ", "Bearer sfk_wrong", "Basic x"])
def test_everything_else_is_refused(client, key, authorization):
    response = call(client, authorization)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["code"] == "invalid_api_key"


def test_key_without_bearer_scheme_is_refused(client, key):
    assert call(client, key).status_code == 401


def test_health_stays_public(client):
    assert client.get("/health").status_code == 200


def test_unknown_paths_need_a_key(client):
    assert client.get("/anything").status_code == 401


def test_disable_and_enable(client, sessions, key):
    with sessions() as session:
        accounts.set_active(session, EMAIL, False)
    assert call(client, f"Bearer {key}").status_code == 401

    with sessions() as session:
        accounts.set_active(session, EMAIL, True)
    assert call(client, f"Bearer {key}").status_code == 200


def test_rotation_kills_the_old_key(client, sessions, key):
    with sessions() as session:
        new_key = accounts.rotate_key(session, EMAIL)

    assert call(client, f"Bearer {key}").status_code == 401
    assert call(client, f"Bearer {new_key}").status_code == 200


def test_the_key_is_not_stored(sessions, key):
    with sessions() as session:
        row = session.execute(text("SELECT * FROM users")).one()

    assert key not in [str(value) for value in row]


def test_duplicate_email_is_refused(sessions, key):
    with sessions() as session, pytest.raises(accounts.AccountError):
        accounts.create_user(session, EMAIL, "Other")


def test_cli_creates_lists_and_reports_errors(sessions, capsys):
    assert users_cli(["create", EMAIL, "Client"]) == 0
    key = capsys.readouterr().out.split()[-1]
    assert users_cli(["list"]) == 0
    assert key not in capsys.readouterr().out
    assert users_cli(["disable", "nobody@example.com"]) == 1


def test_migrations_match_models_and_have_one_head(sessions):
    assert len(ScriptDirectory.from_config(Config(ALEMBIC_INI)).get_heads()) == 1
    with sessions.kw["bind"].connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_missing_database_url_is_an_error(monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", HOST)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(MissingSettingError, match="DATABASE_URL"):
        create_app()
