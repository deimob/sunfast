from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from core.database import session_factory

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


@pytest.fixture
def sessions(monkeypatch, tmp_path):
    """A fresh database built by the real migrations."""
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    command.upgrade(Config(ALEMBIC_INI), "head")
    factory = session_factory()
    yield factory
    factory.kw["bind"].dispose()
