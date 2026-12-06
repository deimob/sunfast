"""Database engine and sessions."""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from core.config import require


def session_factory() -> sessionmaker[Session]:
    """Build a session factory for DATABASE_URL. The schema comes from Alembic."""
    return sessionmaker(create_engine(require("DATABASE_URL")), expire_on_commit=False)
