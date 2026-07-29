from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, declarative_base
from urllib.parse import quote_plus

from .config import settings

import os

DATABASE_URL = os.getenv("DATABASE_URL")
if DATABASE_URL:
    if DATABASE_URL.startswith("postgresql://"):
        DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://")
else:
    DATABASE_URL = (
        f"postgresql+psycopg2://{quote_plus(settings.BREVO_DB_USER)}:{quote_plus(settings.BREVO_DB_PASSWORD)}"
        f"@{settings.BREVO_DB_HOST}:{settings.BREVO_DB_PORT}/{settings.BREVO_DB_NAME}"
    )

connect_args = {"sslmode": "require"} if settings.BREVO_DB_SSL.lower() == "true" else {}

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=3600,
    connect_args=connect_args,
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()
Base.metadata.schema = "brevo"


def ensure_schema():
    with engine.connect() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS brevo"))
        conn.commit()
        
        # Execute each alteration individually and ignore errors if the tables do not exist yet
        for stmt in [
            "ALTER TABLE brevo.contact_lists ADD COLUMN IF NOT EXISTS inquiry_types JSON DEFAULT '[]'::json;",
            "ALTER TABLE brevo.templates ADD COLUMN IF NOT EXISTS description VARCHAR;",
            "ALTER TABLE brevo.campaigns ALTER COLUMN list_id DROP NOT NULL;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS segment_id VARCHAR;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS sender VARCHAR;",
            "ALTER TABLE brevo.campaigns ADD COLUMN IF NOT EXISTS preview_text VARCHAR;"
        ]:
            try:
                conn.execute(text(stmt))
                conn.commit()
            except Exception:
                pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
