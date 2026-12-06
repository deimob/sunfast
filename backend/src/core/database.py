"""Database engine and sessions."""

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from core.config import require


def session_factory() -> sessionmaker[Session]:
    """Build a session factory for DATABASE_URL. The schema comes from Alembic."""
    engine = create_engine(require("DATABASE_URL"))
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def enforce_foreign_keys(connection, _record) -> None:
            # SQLite ignores foreign keys unless asked to enforce them on every connection.
            connection.execute("PRAGMA foreign_keys=ON")

    return sessionmaker(engine, expire_on_commit=False)
