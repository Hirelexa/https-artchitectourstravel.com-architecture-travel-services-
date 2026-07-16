import os
import importlib
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.database import init_db, SessionLocal

auth_service = importlib.import_module("backend.auth-service.app.main")
booking_service = importlib.import_module("backend.booking-service.app.main")
catalogue_service = importlib.import_module("backend.catalogue-service.app.main")
crm_service = importlib.import_module("backend.crm-service.app.main")
operations_service = importlib.import_module("backend.operations-service.app.main")
tours_service = importlib.import_module("backend.tours_service.app.app")
we_travel_service = importlib.import_module("backend.we_travel_service.app.app")


def ensure_postgres_db_exists(db_name: str):
    import psycopg2
    from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
    user = os.getenv("POSTGRES_USER", "postgres")
    password = os.getenv("POSTGRES_PASSWORD", "akarsh123")
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5432")
    try:
        conn = psycopg2.connect(
            dbname="postgres",
            user=user,
            password=password,
            host=host,
            port=port
        )
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        cursor = conn.cursor()
        cursor.execute(f"SELECT 1 FROM pg_catalog.pg_database WHERE datname = '{db_name}';")
        exists = cursor.fetchone()
        if not exists:
            print(f"Database '{db_name}' does not exist. Creating...")
            cursor.execute(f"CREATE DATABASE {db_name};")
            print(f"Database '{db_name}' created successfully.")
        else:
            print(f"Database '{db_name}' already exists.")
        cursor.close()
        conn.close()
    except Exception as e:
        print(f"[Warning] Failed to check/create database '{db_name}': {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure central database exists
    ensure_postgres_db_exists(os.getenv("POSTGRES_DB", "travel_os"))

    # 1. Main Database Initialization
    init_db()
    db = SessionLocal()
    try:
        auth_service.seed_initial_data(db)
        catalogue_service.seed_initial_data(db)
    finally:
        db.close()

    # 2. Tours Service Initialization & Seeding
    try:
        from backend.tours_service.app.db_config import Base as ToursBase, engine as tours_engine
        from backend.tours_service.app.seed import run as run_tours_seed
        ToursBase.metadata.create_all(bind=tours_engine)
        print("Tours database tables initialized.")
        # Only seed if db has 0 destinations
        from backend.tours_service.app.db_config import SessionLocal as ToursSessionLocal
        from backend.tours_service.app.models import Destination
        tours_db = ToursSessionLocal()
        try:
            if tours_db.query(Destination).count() == 0:
                print("Seeding tours database...")
                run_tours_seed()
            else:
                print("Tours database already seeded. Skipping.")
        finally:
            tours_db.close()
    except Exception as e:
        print(f"[Warning] Failed to initialize/seed tours database: {e}")

    # 3. We Travel Service Initialization & Seeding
    try:
        from backend.we_travel_service.app.db_config import Base as WeTravelBase, engine as wetravel_engine
        from backend.we_travel_service.seed import seed_db as seed_wetravel_db
        WeTravelBase.metadata.create_all(bind=wetravel_engine)
        print("We Travel database tables initialized.")
        # Only seed if database has 0 contacts
        from backend.we_travel_service.app.db_config import SessionLocal as WeTravelSessionLocal
        from backend.we_travel_service.app.models import Contact
        wetravel_db = WeTravelSessionLocal()
        try:
            if wetravel_db.query(Contact).count() == 0:
                print("Seeding We Travel database...")
                seed_wetravel_db()
            else:
                print("We Travel database already seeded. Skipping.")
        finally:
            wetravel_db.close()
    except Exception as e:
        print(f"[Warning] Failed to initialize/seed we_travel database: {e}")

    yield


app = FastAPI(title="Travel OS API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000,http://localhost:5173").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_service.router, tags=["Auth"])
app.include_router(booking_service.router, tags=["Booking"])
app.include_router(catalogue_service.router, tags=["Catalogue"])
app.include_router(crm_service.router, tags=["CRM"])
app.include_router(operations_service.router, tags=["Operations"])

# Mount Tours & We Travel Sub-apps
app.mount("/tours", tours_service.app)
app.mount("/we-travel", we_travel_service.app)


@app.get("/health")
def health_check():
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True)

