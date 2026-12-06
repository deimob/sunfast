from alembic import context
from sqlalchemy import create_engine

from core import logistics_models  # noqa: F401  (registers the tables)
from core.config import require
from core.models import Base

engine = create_engine(require("DATABASE_URL"))
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
