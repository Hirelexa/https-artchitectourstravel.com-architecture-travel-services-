import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from .db_config import engine, Base
from .routers.v1 import (
    auth, crm, trips, tours, bookings, payments,
    portal, content, ai, analytics, uploads, users, network,
    itinerary_docs, library_blocks, public_tours, public_destinations, public_bookings,
    marketing, site_reviews, resources,
)
from .realtime import models as realtime_models  # noqa: F401 - registers webhook_outbox/webhook_inbox on Base
from .realtime.receiver import router as webhooks_router
from .realtime.stream import router as realtime_stream_router
from .config import settings
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    from sqlalchemy import text
    try:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE we_travel.destinations ADD COLUMN IF NOT EXISTS destination_type VARCHAR DEFAULT 'tours'"))
            conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS description TEXT"))
            conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS customer_email VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS customer_email VARCHAR"))
    except Exception as e:
        print(f"Error running migration: {e}")
    Base.metadata.create_all(bind=engine)
    yield

app = FastAPI(title="Artchitectours API", version="1.0.0", lifespan=lifespan)


_origins = list({
    settings.FRONTEND_URL,
    os.getenv("FRONTEND_URL", "http://localhost:5173"),
    "http://localhost:3000",
    # artchitectours-grid-journey (trips site)
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    # architectural-canvas (tours site)
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    # A-T-T (ops admin)
    "http://localhost:5175",
    "http://127.0.0.1:5175",
    # A-T-T (ops admin) dev server, run on a separate port from architectural-canvas
    # since both default to 5173.
    "http://localhost:5180",
    # artchitectours-grid-journey (public marketing site) dev server — Vite falls back to
    # 8081+ when 8080 is already taken by another local instance.
    "http://localhost:8080",
    "http://localhost:8081",
    "http://localhost:8082",
})

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve uploaded files
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")

app.include_router(auth.router,      prefix="/api/v1/auth",       tags=["Auth"])
app.include_router(crm.router,       prefix="/api/v1",            tags=["CRM"])
app.include_router(trips.router,     prefix="/api/v1/trips",      tags=["Trips"])
app.include_router(tours.router,     prefix="/api/v1/tours",      tags=["Tours"])
app.include_router(public_tours.router, prefix="/api/v1/public/tours", tags=["Public Tours"])
app.include_router(public_destinations.router, prefix="/api/v1/public/destinations", tags=["Public Destinations"])
app.include_router(public_bookings.router, prefix="/api/v1/public/bookings", tags=["Public Bookings"])
app.include_router(bookings.router,  prefix="/api/v1/bookings",   tags=["Bookings"])
app.include_router(payments.router,  prefix="/api/v1/payments",   tags=["Payments"])
app.include_router(portal.router,    prefix="/api/v1/portal",     tags=["Portal"])
app.include_router(content.router,   prefix="/api/v1/cms",        tags=["CMS"])
app.include_router(ai.router,        prefix="/api/v1/ai",         tags=["AI"])
app.include_router(analytics.router, prefix="/api/v1/analytics",  tags=["Analytics"])
app.include_router(uploads.router,   prefix="/api/v1/upload",     tags=["Uploads"])
app.include_router(users.router,          prefix="/api/v1/users",           tags=["Users"])
app.include_router(network.router,         prefix="/api/v1/network",         tags=["Network"])
app.include_router(itinerary_docs.router,  prefix="/api/v1/itinerary-docs",  tags=["Itinerary Docs"])
app.include_router(library_blocks.router,  prefix="/api/v1/library-blocks",  tags=["Library Blocks"])
app.include_router(marketing.router,       prefix="/api/v1/marketing",      tags=["Marketing"])
app.include_router(site_reviews.router,    prefix="/api/v1/site-reviews",   tags=["Site Reviews"])
app.include_router(resources.router,       prefix="/api/v1/resources",      tags=["Resources"])
app.include_router(webhooks_router,        tags=["Webhooks"])
app.include_router(realtime_stream_router, tags=["Realtime"])


@app.get("/")
def read_root():
    return {"message": "Artchitectours API", "docs": "/docs", "version": "1.0.0"}



