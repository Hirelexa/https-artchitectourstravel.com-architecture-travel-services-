import os
import importlib
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend", ".env"))

from fastapi import FastAPI

from backend.database import init_db, SessionLocal

auth_service = importlib.import_module("backend.auth-service.app.main")
booking_service = importlib.import_module("backend.booking-service.app.main")
catalogue_service = importlib.import_module("backend.catalogue-service.app.main")
crm_service = importlib.import_module("backend.crm-service.app.main")
operations_service = importlib.import_module("backend.operations-service.app.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        auth_service.seed_initial_data(db)
        catalogue_service.seed_initial_data(db)
    finally:
        db.close()
    yield


app = FastAPI(title="Travel OS API", version="1.0.0", lifespan=lifespan)

app.include_router(auth_service.router, tags=["Auth"])
app.include_router(booking_service.router, tags=["Booking"])
app.include_router(catalogue_service.router, tags=["Catalogue"])
app.include_router(crm_service.router, tags=["CRM"])
app.include_router(operations_service.router, tags=["Operations"])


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
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True)
