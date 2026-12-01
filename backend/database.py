import os
import importlib
from urllib.parse import quote_plus
from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    POSTGRES_USER = os.getenv("POSTGRES_USER", "postgres")
    POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "akarsh123")
    POSTGRES_DB = os.getenv("POSTGRES_DB", "travel_os")
    POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
    POSTGRES_PORT = os.getenv("POSTGRES_PORT", "5432")
    DATABASE_URL = f"postgresql://{quote_plus(POSTGRES_USER)}:{quote_plus(POSTGRES_PASSWORD)}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
else:
    # Normalize to postgresql:// for SQLAlchemy compatibility
    if DATABASE_URL.startswith("postgresql+psycopg2://"):
        DATABASE_URL = DATABASE_URL.replace("postgresql+psycopg2://", "postgresql://")

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def init_db():
    # Ensure all schemas exist in PostgreSQL
    schemas = ["auth", "booking", "catalogue", "crm", "operations", "tours", "we_travel", "trip", "brevo"]
   
    with engine.connect() as conn:
        for schema in schemas:
            conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema}"))
        conn.commit()

    # Import all models to register them on Base.metadata
    services = ["auth-service", "booking-service", "catalogue-service", "crm-service", "operations-service", "ai-service", "trip-service"]
    for service in services:
        try:
            importlib.import_module(f"backend.{service}.app.models")
        except ModuleNotFoundError:
            pass
        except Exception as e:
            print(f"[Warning] Failed to import models for {service}: {e}")

    Base.metadata.create_all(bind=engine)

    # Migration: add dynamic newsletter columns to trip.inquiries.
    # per_statement: each statement commits on its own, so one failure can't
    # roll back the others (audit 30/11); failures are logged.
    try:
        from backend.we_travel_service.app.startup_migrations import per_statement
        with per_statement(engine, "trip/we_travel inquiries migration") as conn:
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS interests VARCHAR"))
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS country VARCHAR"))
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS favorite_destinations VARCHAR"))
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS brevo_contact_id VARCHAR"))
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS extra_fields TEXT"))
            # CRM inquiry lifecycle (plan Step 5 / Phase 2)
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ"))
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS assigned_user_id VARCHAR"))
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS source VARCHAR"))
            # Client feedback 23/11 §4 / §10: contact-form fields with their own columns
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS city VARCHAR"))
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS preferred_date DATE"))
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS package_type VARCHAR"))
            conn.execute(text("ALTER TABLE trip.inquiries ADD COLUMN IF NOT EXISTS duration VARCHAR"))
            conn.execute(text("ALTER TABLE trip.inquiries ALTER COLUMN status SET DEFAULT 'New'"))
            conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN IF NOT EXISTS customizable BOOLEAN DEFAULT FALSE"))
            conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN IF NOT EXISTS duration VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.users ADD COLUMN IF NOT EXISTS first_name VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.users ADD COLUMN IF NOT EXISTS last_name VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.users ADD COLUMN IF NOT EXISTS phone VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.users ADD COLUMN IF NOT EXISTS country VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.users ADD COLUMN IF NOT EXISTS job_title VARCHAR"))
    except Exception as migration_err:
        print("[Warning] Failed to run inquiries columns migration:", migration_err)

    # Migration: extend the users.role enum with MANAGER/STAFF (must run outside
    # the block above — ALTER TYPE ... ADD VALUE cannot execute in the same
    # transaction as other statements on Postgres).
    try:
        with engine.begin() as conn:
            conn.execute(text("ALTER TYPE userrole ADD VALUE IF NOT EXISTS 'MANAGER'"))
        with engine.begin() as conn:
            conn.execute(text("ALTER TYPE userrole ADD VALUE IF NOT EXISTS 'STAFF'"))
    except Exception as migration_err:
        print("[Warning] Failed to run user role enum migration:", migration_err)
