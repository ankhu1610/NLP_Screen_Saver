from alembic import context
from sqlalchemy import create_engine

from screener.config import Settings
from screener.db.models import metadata

cfg = Settings()
if not cfg.database_url_owner:
    raise RuntimeError("Migrations require DATABASE_URL_OWNER")
url = cfg.database_url_owner.get_secret_value()
if context.is_offline_mode():
    context.configure(url=url, target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url)
    with engine.begin() as conn:
        context.configure(connection=conn, target_metadata=metadata)
        context.run_migrations()
    engine.dispose()
