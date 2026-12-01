from sqlalchemy import create_engine, pool
from sqlalchemy.engine import make_url

from alembic import context
from radar.core.config import settings
from radar.db.models import Base

database_url = settings.database_url
if not database_url:
    raise RuntimeError("Set DATABASE_URL to the PostgreSQL database to migrate.")

url = make_url(database_url)
if url.drivername == "postgresql":
    url = url.set(drivername="postgresql+psycopg")

if url.get_backend_name() != "postgresql":
    raise RuntimeError("Alembic migrations require a PostgreSQL DATABASE_URL.")

if context.is_offline_mode():
    context.configure(
        url=url,
        target_metadata=Base.metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=Base.metadata,
                compare_server_default=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
