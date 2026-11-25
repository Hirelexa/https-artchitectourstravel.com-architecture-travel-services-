import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .config import settings
from .db_config import engine, Base, ensure_schema
from . import models  # noqa: F401  (registers models on Base.metadata)
from .routers.v1 import health, contacts, segments, campaigns, templates, automations, dashboard, public, forms, transactional, webhooks, tracking



@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_schema()
    Base.metadata.create_all(bind=engine)
    from .db_config import SessionLocal
    from ..seed import ensure_predefined_templates
    db = SessionLocal()
    try:
        ensure_predefined_templates(db)
        # Client feedback 26/11: standard contact fields (field dictionary).
        from .contact_fields import ensure_contact_fields
        ensure_contact_fields(db)
    finally:
        db.close()
    yield


app = FastAPI(title="Artchitectours Marketing API", version="1.0.0", lifespan=lifespan)

# cf261126 marketing: links, images, tracking and unsubscribe URLs in emails
# are built from APP_URL — warn loudly at import time (this also runs when the
# app is mounted under the root main.py, where sub-app lifespans never fire).
from .tracking_tokens import warn_if_local_app_url  # noqa: E402
warn_if_local_app_url()


_origins = list({
    settings.FRONTEND_URL,
    "http://localhost:3000",
    # artchitectours-grid-journey (trips site)
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    # architectural-canvas (tours site)
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    # A-T-T (admin portal)
    "http://localhost:5175",
    "http://127.0.0.1:5175",
    "http://localhost:5180",
    "http://localhost:8080",
    "http://localhost:8081",
    "http://localhost:8082",
    "https://architectural-canvas-three.vercel.app",
})

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve locally-stored campaign/template attachments
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")

app.include_router(health.router, prefix="/api/v1", tags=["Health"])
app.include_router(contacts.router, prefix="/api/v1/contacts", tags=["Contacts"])
app.include_router(segments.router, prefix="/api/v1/segments", tags=["Segments"])
app.include_router(campaigns.router, prefix="/api/v1/campaigns", tags=["Campaigns"])
app.include_router(templates.router, prefix="/api/v1/templates", tags=["Templates"])
app.include_router(automations.router, prefix="/api/v1/automations", tags=["Automations"])
app.include_router(dashboard.router, prefix="/api/v1/dashboard", tags=["Dashboard"])
app.include_router(public.router, prefix="/api/v1/public", tags=["Public"])
app.include_router(webhooks.router, prefix="/api/v1/webhooks", tags=["Webhooks"])
app.include_router(forms.router, prefix="/api/v1/forms", tags=["Forms"])
app.include_router(transactional.router, prefix="/api/v1/transactional", tags=["Transactional"])
app.include_router(tracking.router, prefix="/api/v1/tracking", tags=["Tracking"])


@app.get("/")
def read_root():
    return {"message": "Artchitectours Marketing API", "docs": "/docs", "version": "1.0.0"}
