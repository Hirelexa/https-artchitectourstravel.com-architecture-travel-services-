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
DB_HOST = os.getenv("WE_TRAVEL_DB_HOST", os.getenv("DB_HOST", "localhost"))
DB_PORT = os.getenv("WE_TRAVEL_DB_PORT", os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("WE_TRAVEL_DB_NAME", os.getenv("DB_NAME", "postgres"))
DB_USER = os.getenv("WE_TRAVEL_DB_USER", os.getenv("DB_USER"))
DB_PASSWORD = os.getenv("WE_TRAVEL_DB_PASSWORD", os.getenv("DB_PASSWORD"))
DB_SSL = os.getenv("WE_TRAVEL_DB_SSL", os.getenv("DB_SSL", "false")).lower() == "true"

# Optional: explicit CA file for SSL (recommended for production)
DB_SSL_CA = os.getenv("WE_TRAVEL_DB_SSL_CA", os.getenv("DB_SSL_CA"))  # e.g. C:\certs\mysql_ca.pem or /etc/ssl/certs/ca.pem

# Basic sanity checks
if not DB_USER or not DB_PASSWORD:
    raise RuntimeError("WE_TRAVEL_DB_USER / DB_USER or WE_TRAVEL_DB_PASSWORD / DB_PASSWORD is not set in environment/.env")

# -------------------------------------------------------------------
# Build the SQLAlchemy URL from DB_* values ONLY
# -------------------------------------------------------------------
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
