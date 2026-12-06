import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from starlette.testclient import TestClient

from core.database import session_factory
from core.models import Company
from main import create_app
from services import accounts, seed

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
DEMO = Path(__file__).resolve().parents[1] / "seed" / "demo.json"
HOST = "localhost:8020"
EMAIL = "ana@example.com"
CODE = "test-access-code-1"
WEBHOOK_TOKEN = "test-webhook-token"

sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture
def sessions(monkeypatch, tmp_path):
    """A fresh database built by the real migrations."""
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    command.upgrade(Config(ALEMBIC_INI), "head")
    factory = session_factory()
    yield factory
    factory.kw["bind"].dispose()


@pytest.fixture
def app(sessions, monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", HOST)
    monkeypatch.setenv("PUBLIC_URL", f"http://{HOST}")
    monkeypatch.setenv("GMAIL_WEBHOOK_TOKEN", WEBHOOK_TOKEN)
    return create_app()


@pytest.fixture
def client(app):
    with TestClient(app, base_url=f"http://{HOST}") as test_client:
        yield test_client


@pytest.fixture
def user(sessions):
    """Ana, an active user."""
    with sessions() as session:
        session.add(Company(name="Test Co"))
        session.commit()
        accounts.create_user(session, EMAIL, "Ana", "client", "Test Co", CODE)


@pytest.fixture
def demo(sessions):
    """The demo companies, users, trips and quotes."""
    with sessions() as session:
        seed.load(session, json.loads(DEMO.read_text(encoding="utf-8")))


@pytest.fixture
def freeze(monkeypatch):
    """Fix the date the tools see as today; call the result with (year, month, day) to move it."""

    def set_date(year, month, day):
        moment = datetime(year, month, day, 12, tzinfo=UTC)
        monkeypatch.setattr("api.trip_tools.utcnow", lambda: moment)

    set_date(2026, 12, 5)
    return set_date
