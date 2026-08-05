import os
import importlib
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.database import init_db, SessionLocal, get_db

auth_service = importlib.import_module("backend.auth-service.app.main")
booking_service = importlib.import_module("backend.booking-service.app.main")
catalogue_service = importlib.import_module("backend.catalogue-service.app.main")
crm_service = importlib.import_module("backend.crm-service.app.main")
operations_service = importlib.import_module("backend.operations-service.app.main")
tours_service = importlib.import_module("backend.tours_service.app.app")
we_travel_service = importlib.import_module("backend.we_travel_service.app.app")
trip_service = importlib.import_module("backend.trip-service.app.main")
brevo_services = importlib.import_module("backend.brevo_services.app.app")


class PrefixRestorerMiddleware:
    """Restores the prefix Starlette strips on mount so the sub-app's own
    hardcoded absolute paths (e.g. "/api/v1/trip/inquiries") still match."""
    def __init__(self, app, prefix: str):
        self.app = app
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            scope["path"] = self.prefix + scope["path"]
            if "raw_path" in scope:
                scope["raw_path"] = self.prefix.encode("utf-8") + scope["raw_path"]
        await self.app(scope, receive, send)


class SiteStatsRedirectMiddleware:
    """Redirects/rewrites incoming requests for we-travel site-stats path
    to call the trip-service endpoints internally, keeping URLs intact."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            path = scope["path"]
            if path in ("/we-travel/api/v1/site-stats", "/we-travel/api/v1/site-stats/"):
                scope["path"] = "/api/v1/trip/site-stats"
                if "raw_path" in scope:
                    scope["raw_path"] = b"/api/v1/trip/site-stats"
        await self.app(scope, receive, send)


def ensure_postgres_db_exists(db_name: str):
    import psycopg2
    import re
    from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
    
    db_url = os.getenv("DATABASE_URL")
    if db_url:
        m = re.match(r"postgresql(?:\+psycopg2)?://([^:]+):([^@]+)@([^:]+):(\d+)/(.+)", db_url)
        if m:
            user = m.group(1)
            password = m.group(2)
            host = m.group(3)
            port = m.group(4)
        else:
            user = os.getenv("POSTGRES_USER", "postgres")
            password = os.getenv("POSTGRES_PASSWORD", "akarsh123")
            host = os.getenv("POSTGRES_HOST", "localhost")
            port = os.getenv("POSTGRES_PORT", "5432")
    else:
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
            cursor.execute(f'CREATE DATABASE "{db_name}";')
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
    db_name = os.getenv("POSTGRES_DB")
    if not db_name:
        db_url = os.getenv("DATABASE_URL")
        if db_url:
            db_name = db_url.split("/")[-1].split("?")[0]
        else:
            db_name = "ATT_DB"
    ensure_postgres_db_exists(db_name)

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
        from sqlalchemy import text as tours_text
        try:
            with tours_engine.begin() as conn:
                for tours_tbl in ("testimonials", "event_offers", "event_categories", "event_process_steps"):
                    conn.execute(tours_text(f"ALTER TABLE tours.{tours_tbl} ADD COLUMN IF NOT EXISTS language VARCHAR(10) NOT NULL DEFAULT 'ENG'"))
        except Exception as migration_error:
            print(f"[Warning] Migration for tours.*.language failed: {migration_error}")
        ToursBase.metadata.create_all(bind=tours_engine)
        print("Tours database tables initialized.")
    except Exception as e:
        print(f"[Warning] Failed to initialize tours database tables: {e}")

    try:
        from backend.tours_service.app.db_config import SessionLocal as ToursSessionLocal
        from backend.tours_service.app.models import Destination
        try:
            from backend.tours_service.app.seed import run as run_tours_seed
            tours_db = ToursSessionLocal()
            try:
                if tours_db.query(Destination).count() == 0:
                    print("Seeding tours database...")
                    run_tours_seed()
                else:
                    print("Tours database already seeded. Skipping.")
            finally:
                tours_db.close()
        except ModuleNotFoundError:
            pass
    except Exception as e:
        print(f"[Warning] Failed to seed tours database: {e}")

    # 3. We Travel Service Initialization & Seeding
    try:
        from backend.we_travel_service.app.db_config import Base as WeTravelBase, engine as wetravel_engine
        from sqlalchemy import text
        try:
            with wetravel_engine.begin() as conn:
                conn.execute(text("ALTER TABLE we_travel.destinations ADD COLUMN IF NOT EXISTS destination_type VARCHAR DEFAULT 'tours'"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS stripe_payment_intent_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS stripe_checkout_session_id VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS receipt_url VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS refund_status VARCHAR DEFAULT 'none'"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS refunded_amount DOUBLE PRECISION DEFAULT 0.0"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS customer_name VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS customer_email VARCHAR"))
                conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS raw_metadata TEXT"))
        except Exception as migration_error:
            print(f"[Warning] Migration for destinations/payments failed: {migration_error}")
        WeTravelBase.metadata.create_all(bind=wetravel_engine)
        print("We Travel database tables initialized.")

        # Migration to add new metadata columns to trips
        try:
            with wetravel_engine.begin() as conn:
                conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN IF NOT EXISTS customizable BOOLEAN DEFAULT FALSE"))
                conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN IF NOT EXISTS duration VARCHAR"))
                
                # Base backfill updates
                conn.execute(text("UPDATE we_travel.trips SET customizable = TRUE WHERE customizable IS NULL OR customizable = FALSE"))
                conn.execute(text("UPDATE we_travel.trips SET min_pax = 1 WHERE min_pax IS NULL"))
                conn.execute(text("UPDATE we_travel.trips SET max_pax = 25 WHERE max_pax IS NULL"))
                conn.execute(text("UPDATE we_travel.trips SET duration = '4h' WHERE duration IS NULL AND (duration_days IS NULL OR duration_days <= 1)"))
        except Exception as migration_error:
            print(f"[Warning] Migration for trips columns failed: {migration_error}")

        # Description parsing backfill
        try:
            import re
            with wetravel_engine.connect() as conn:
                trips = conn.execute(text("SELECT id, description FROM we_travel.trips WHERE duration = '4h' OR min_pax = 1 OR max_pax = 25")).fetchall()
                for trip_id, desc in trips:
                    if not desc:
                        continue
                    
                    # Customizable
                    customizable = None
                    custom_match = re.search(r"Customizable\s+tour:\s*([Yy]es|[Nn]o)", desc, re.IGNORECASE)
                    if custom_match:
                        customizable = custom_match.group(1).strip().lower() == "yes"
                    
                    # Pax
                    min_pax = None
                    max_pax = None
                    min_match = re.search(r"Minimum\s+group\s+size:\s*(\d+)", desc, re.IGNORECASE)
                    if min_match:
                        min_pax = int(min_match.group(1))
                    max_match = re.search(r"Maximum\s+group\s+size:\s*(\d+)", desc, re.IGNORECASE)
                    if max_match:
                        max_pax = int(max_match.group(1))
                    if max_pax is None:
                        rec_match = re.search(r"(?:Max\.\s+)?recommended\s+group\s+size\s+per\s+guide:\s*(\d+)", desc, re.IGNORECASE)
                        if rec_match:
                            max_pax = int(rec_match.group(1))
                            if min_pax is None:
                                min_pax = 1
                    
                    # Duration
                    duration = None
                    duration_match = re.search(r"Duration:\s*([^\r\n]+?)(?=\s*(?:Languages|Customizable|Max\.|recommended|Minimum|Maximum|DESCRIPTION\s*-|$))", desc, re.IGNORECASE)
                    if duration_match:
                        raw_duration = duration_match.group(1).strip()
                        hour_match = re.search(r"(\d+)\s*(?:hour|hr)s?", raw_duration, re.IGNORECASE)
                        if hour_match:
                            duration = f"{hour_match.group(1)}h"
                        else:
                            day_match = re.search(r"(\d+)\s*days?", raw_duration, re.IGNORECASE)
                            if day_match:
                                duration = f"{day_match.group(1)} Days"
                            else:
                                duration = raw_duration
                    
                    update_parts = []
                    params = {"trip_id": trip_id}
                    if customizable is not None:
                        update_parts.append("customizable = :customizable")
                        params["customizable"] = customizable
                    if min_pax is not None:
                        update_parts.append("min_pax = :min_pax")
                        params["min_pax"] = min_pax
                    if max_pax is not None:
                        update_parts.append("max_pax = :max_pax")
                        params["max_pax"] = max_pax
                    if duration is not None:
                        update_parts.append("duration = :duration")
                        params["duration"] = duration
                    
                    if update_parts:
                        query = f"UPDATE we_travel.trips SET {', '.join(update_parts)} WHERE id = :trip_id"
                        conn.execute(text(query), params)
                conn.commit()
        except Exception as parse_err:
            print(f"[Warning] Failed to run trips description parsing migration: {parse_err}")
    except Exception as e:
        print(f"[Warning] Failed to initialize we_travel database tables: {e}")

    try:
        from backend.we_travel_service.seed import seed_db as seed_wetravel_db
        seed_wetravel_db()
    except Exception as e:
        print(f"[Warning] Failed to seed we_travel database: {e}")

    # 4. Brevo Services Initialization
    try:
        from backend.brevo_services.app.db_config import (
            Base as BrevoBase,
            engine as brevo_engine,
            ensure_schema as ensure_brevo_schema,
        )
        ensure_brevo_schema()
        BrevoBase.metadata.create_all(bind=brevo_engine)
        print("Brevo services database tables initialized.")
    except Exception as e:
        print(f"[Warning] Failed to initialize brevo_services database tables: {e}")

    # try:
    #     from backend.brevo_services.seed import seed_db as seed_brevo_db
    #     seed_brevo_db()
    # except Exception as e:
    #     print(f"[Warning] Failed to seed brevo_services database: {e}")

    yield


app = FastAPI(title="Travel OS API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5174,http://127.0.0.1:5174,"
        "http://localhost:5175,http://127.0.0.1:5175,"
        "http://localhost:5180,"
        "http://localhost:8080,http://localhost:8081,http://localhost:8082",
    ).split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(SiteStatsRedirectMiddleware)

app.include_router(auth_service.router, tags=["Auth"])
app.include_router(booking_service.router, tags=["Booking"])
app.include_router(catalogue_service.router, tags=["Catalogue"])
app.include_router(crm_service.router, tags=["CRM"])
app.include_router(operations_service.router, tags=["Operations"])

# Mount Tours & We Travel Sub-apps
app.mount("/tours", tours_service.app)
app.mount("/we-travel", we_travel_service.app)
app.mount("/brevo", brevo_services.app)

# Serve local uploads static files from root
os.makedirs("uploads", exist_ok=True)
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")

# Trip service defines its own routes with an absolute "/api/v1/trip/..." prefix
# already baked in, so restore that prefix after Starlette strips it on mount.
app.mount("/api/v1/trip", PrefixRestorerMiddleware(trip_service.app, "/api/v1/trip"))


@app.get("/health")
def health_check():
    return {"status": "ok"}

    try:
        for name, cmd in commands.items():
            if name == "celery-worker" and not redis_online:
                print("[Launcher] Redis is offline. Skipping celery-worker startup. (Background tasks will execute in-process/mock locally).")
                continue
            print(f"Launching {name}...")
            # Spawn service in the background
            p = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1
            )
            processes[name] = p
            
            # Start background thread to read and print service logs
            t = threading.Thread(target=stream_logs, args=(name, p), daemon=True)
            t.start()
            threads.append(t)
            
            # Brief pause to ensure DB schemas compile before next service starts
            time.sleep(1.5)

        print("\n" + "="*60)
        print(" All services started successfully!")
        print(" Press Ctrl+C to terminate all services.")
        print("="*60)
        print("API Endpoints Mapping:")
        print(" - Gateway Entrypoint: http://localhost:8000")
        print(" - Auth & RBAC API   : http://localhost:8000/api/v1/auth")
        print(" - Catalogue API     : http://localhost:8000/api/v1/catalogue")
        print(" - Booking API       : http://localhost:8000/api/v1/bookings")
        print(" - CRM & leads API   : http://localhost:8000/api/v1/crm")
        print(" - Operations API    : http://localhost:8000/api/v1/operations")
        print(" - AI Vector API     : http://localhost:8000/api/v1/ai")
        print(" - Trip API          : http://localhost:8000/api/v1/trip")
        print("="*60 + "\n")

        # Keep parent script running to monitor status
        while True:
            for name, p in list(processes.items()):
                if p.poll() is not None:
                    print(f"\n[Warning] Service '{name}' shut down unexpectedly (code: {p.returncode}).")
                    del processes[name]
            time.sleep(2)

    except KeyboardInterrupt:
        print("\n" + "="*60)
        print(" KeyboardInterrupt detected! Cleaning up all background services...")
        print("="*60)
        for name, p in processes.items():
            print(f"Stopping '{name}'...")
            p.terminate()
            
        time.sleep(1)
        
        # Force terminate if any still running
        for name, p in processes.items():
            if p.poll() is None:
                p.kill()
        print("All processes stopped successfully.")

if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True, reload_dirs=["backend"])

# Force reload trigger 2026-07-20-blog-tag-fixed

