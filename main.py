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


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True)
