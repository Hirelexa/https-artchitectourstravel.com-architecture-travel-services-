from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

if settings.database_url.startswith("sqlite"):
    # Local development / previews only (TOURS_DATABASE_URL=sqlite:///…): SQLite
    # has no schemas, so the "tours" schema is mapped away. Production uses Postgres.
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.ext.compiler import compiles

    @compiles(JSONB, "sqlite")
    def _jsonb_as_json(_type, _compiler, **_kw):  # pragma: no cover - dev only
        return "JSON"

    engine = create_engine(
        settings.database_url, connect_args={"check_same_thread": False}
    ).execution_options(schema_translate_map={"tours": None})
else:
    engine = create_engine(settings.database_url, pool_pre_ping=True)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


from sqlalchemy import MetaData

class Base(DeclarativeBase):
    metadata = MetaData(schema="tours")


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
