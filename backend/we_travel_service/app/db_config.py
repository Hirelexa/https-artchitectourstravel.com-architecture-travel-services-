from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from urllib.parse import quote_plus
from dotenv import load_dotenv
import os

# Load .env from project root
load_dotenv()

# -------------------------------------------------------------------
# Read DB settings from environment (with fallback for coexistence)
# -------------------------------------------------------------------
DATABASE_URL = os.getenv("DATABASE_URL")

if DATABASE_URL:
    if DATABASE_URL.startswith("postgresql://"):
        DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://")
    import re
    m = re.match(r"postgresql(?:\+psycopg2)?://([^:]+):([^@]+)@([^:]+):(\d+)/(.+)", DATABASE_URL)
    if m:
        DB_USER = m.group(1)
        DB_PASSWORD = m.group(2)
        DB_HOST = m.group(3)
        DB_PORT = m.group(4)
        DB_NAME = m.group(5)
    else:
        DB_USER = "postgres"
        DB_PASSWORD = "akarsh123"
        DB_HOST = "localhost"
        DB_PORT = "5432"
        DB_NAME = "ATT_DB"
    DB_SSL = os.getenv("WE_TRAVEL_DB_SSL", "false").lower() == "true"
else:
    DB_HOST = os.getenv("WE_TRAVEL_DB_HOST", os.getenv("DB_HOST", "localhost"))
    DB_PORT = os.getenv("WE_TRAVEL_DB_PORT", os.getenv("DB_PORT", "5432"))
    DB_NAME = os.getenv("WE_TRAVEL_DB_NAME", os.getenv("DB_NAME", "postgres"))
    DB_USER = os.getenv("WE_TRAVEL_DB_USER", os.getenv("DB_USER"))
    DB_PASSWORD = os.getenv("WE_TRAVEL_DB_PASSWORD", os.getenv("DB_PASSWORD"))
    DB_SSL = os.getenv("WE_TRAVEL_DB_SSL", os.getenv("DB_SSL", "false")).lower() == "true"

    if not DB_USER or not DB_PASSWORD:
        raise RuntimeError("WE_TRAVEL_DB_USER / DB_USER or WE_TRAVEL_DB_PASSWORD / DB_PASSWORD is not set in environment/.env")

    DATABASE_URL = (
        f"postgresql+psycopg2://{quote_plus(DB_USER)}:{quote_plus(DB_PASSWORD)}"
        f"@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    )

# Build connect_args safely
connect_args = {}

if DB_SSL:
    if DB_SSL_CA:
        if not os.path.exists(DB_SSL_CA):
            raise RuntimeError(f"DB_SSL_CA is set but file not found: {DB_SSL_CA}")
        connect_args["sslmode"] = "verify-ca"
        connect_args["sslrootcert"] = DB_SSL_CA
    else:
        connect_args["sslmode"] = "require"

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=3600,
    connect_args=connect_args,  # always a dict (may be empty)
    echo=False,  # set True to see SQL statements during local debug
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()
Base.metadata.schema = "we_travel"

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
