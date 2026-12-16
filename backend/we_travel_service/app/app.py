import os
import asyncio
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from .db_config import engine, Base
from .routers.v1 import images
from .routers.v1 import (
    auth, crm, trips, tours, bookings, payments,
    portal, content, ai, analytics, uploads, users, network,
    itinerary_docs, library_blocks, public_tours, public_destinations, public_bookings,
    marketing, site_reviews, resources, suppliers, guides, site_stats, public_settings, payment_links,
)
from .realtime import models as realtime_models  # noqa: F401 - registers webhook_outbox/webhook_inbox on Base
from .realtime.receiver import router as webhooks_router
from .realtime.stream import router as realtime_stream_router
from .routers import mot
from .routers import flights
from .config import settings
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    from sqlalchemy import text
    import re
    from .startup_migrations import per_statement
    from .config import warn_if_localhost_urls
    warn_if_localhost_urls()  # audit 30/11 B8: localhost TRIPS_SITE_URL / APP_URL outside dev
    # Each statement commits on its own (per_statement): one failure used to
    # roll back every column add in this block (audit 30/11: blog_posts.cities
    # missing -> /cms/posts 500). Failures are logged with their statement.
    try:
        with per_statement(engine, "we_travel startup migration") as conn:
            conn.execute(text("ALTER TABLE we_travel.destinations ADD COLUMN IF NOT EXISTS destination_type VARCHAR DEFAULT 'tours'"))
            conn.execute(text("ALTER TABLE we_travel.destinations ADD COLUMN IF NOT EXISTS latitude DOUBLE PRECISION"))
            conn.execute(text("ALTER TABLE we_travel.destinations ADD COLUMN IF NOT EXISTS longitude DOUBLE PRECISION"))
            conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS description TEXT"))
            conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS customer_email VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS trip_id VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS currency VARCHAR DEFAULT 'EUR'"))
            conn.execute(text("ALTER TABLE we_travel.itinerary_docs ADD COLUMN IF NOT EXISTS feedback_data TEXT"))
            conn.execute(text("UPDATE we_travel.itinerary_docs SET status = 'Draft' WHERE UPPER(status::text) = 'DRAFT'"))
            conn.execute(text("UPDATE we_travel.itinerary_docs SET status = 'Shared' WHERE UPPER(status::text) = 'SHARED'"))
            conn.execute(text("UPDATE we_travel.itinerary_docs SET status = 'Confirmed' WHERE UPPER(status::text) = 'CONFIRMED'"))
            conn.execute(text("ALTER TABLE we_travel.payments ADD COLUMN IF NOT EXISTS customer_email VARCHAR"))
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS we_travel.payment_links (
                    id VARCHAR PRIMARY KEY,
                    token VARCHAR UNIQUE NOT NULL,
                    client_name VARCHAR NOT NULL,
                    client_email VARCHAR NOT NULL,
                    client_phone VARCHAR,
                    tour_reference VARCHAR,
                    description TEXT,
                    amount DOUBLE PRECISION NOT NULL,
                    currency VARCHAR NOT NULL DEFAULT 'EUR',
                    status VARCHAR NOT NULL DEFAULT 'pending',
                    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
                    paid_at TIMESTAMP WITH TIME ZONE,
                    payment_method VARCHAR,
                    provider_ref VARCHAR,
                    stripe_payment_intent_id VARCHAR,
                    stripe_checkout_session_id VARCHAR,
                    paypal_order_id VARCHAR,
                    payment_id VARCHAR,
                    created_by VARCHAR,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_payment_links_token ON we_travel.payment_links(token)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_payment_links_status ON we_travel.payment_links(status)"))
            
            # Migration to add new metadata columns to trips
            conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN IF NOT EXISTS customizable BOOLEAN DEFAULT FALSE"))
            conn.execute(text("ALTER TABLE we_travel.trips ADD COLUMN IF NOT EXISTS duration VARCHAR"))

            # Trip packages: currency/deposit/installment fields written by the
            # Create Trip wizard's PackageForm but previously dropped on save
            conn.execute(text("ALTER TABLE we_travel.trip_packages ADD COLUMN IF NOT EXISTS currency VARCHAR DEFAULT 'USD'"))
            conn.execute(text("ALTER TABLE we_travel.trip_packages ADD COLUMN IF NOT EXISTS deposit_amount DOUBLE PRECISION"))
            conn.execute(text("ALTER TABLE we_travel.trip_packages ADD COLUMN IF NOT EXISTS installment_count INTEGER"))

            # Global/trip-specific discount codes & promotion passwords
            conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS trip_id VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS validity_type VARCHAR DEFAULT 'always'"))
            conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS valid_from TIMESTAMPTZ"))
            conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS valid_before_days_from_trip_start INTEGER"))
            conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS category VARCHAR DEFAULT 'discount'"))
            conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS description VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.discounts ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT now()"))
            conn.execute(text("ALTER TABLE we_travel.bookings ADD COLUMN IF NOT EXISTS discount_id VARCHAR"))

            # Manage Trip: bookings/participants enrichment
            conn.execute(text("ALTER TABLE we_travel.bookings ADD COLUMN IF NOT EXISTS package_id VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.bookings ADD COLUMN IF NOT EXISTS source_language VARCHAR(16)"))
            conn.execute(text("ALTER TABLE we_travel.booking_participants ADD COLUMN IF NOT EXISTS email VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.booking_participants ADD COLUMN IF NOT EXISTS phone VARCHAR"))
            conn.execute(text("ALTER TABLE we_travel.booking_participants ADD COLUMN IF NOT EXISTS extra_data TEXT"))

            # CMS sections: language-independent structured media config
            # (trips home hero = one image / one video / three videos)
            conn.execute(text("ALTER TABLE we_travel.cms_sections ADD COLUMN IF NOT EXISTS media_json TEXT"))

            # Client feedback 23/11 §5.3: blog posts tagged with Tours cities
            conn.execute(text("ALTER TABLE we_travel.blog_posts ADD COLUMN IF NOT EXISTS cities TEXT"))

            # MOT & Booking notifications ledger
            conn.execute(text("ALTER TABLE we_travel.mot_bookings ADD COLUMN IF NOT EXISTS source_language VARCHAR(16)"))
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS we_travel.booking_notifications (
                    id VARCHAR PRIMARY KEY,
                    booking_id VARCHAR NOT NULL,
                    booking_type VARCHAR(20) DEFAULT 'regular',
                    notification_type VARCHAR(50) NOT NULL,
                    recipient_email VARCHAR(255) NOT NULL,
                    reference_id VARCHAR(255),
                    language VARCHAR(10) DEFAULT 'en',
                    status VARCHAR(20) DEFAULT 'sent',
                    error_message TEXT,
                    sent_at TIMESTAMPTZ DEFAULT now()
                )
            """))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_we_travel_booking_notifications_booking_id ON we_travel.booking_notifications (booking_id)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_we_travel_booking_notifications_type ON we_travel.booking_notifications (notification_type)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_we_travel_booking_notifications_recipient ON we_travel.booking_notifications (recipient_email)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_we_travel_booking_notifications_ref ON we_travel.booking_notifications (reference_id)"))

            # Base backfill updates
            conn.execute(text("UPDATE we_travel.trips SET customizable = TRUE WHERE customizable IS NULL OR customizable = FALSE"))
            conn.execute(text("UPDATE we_travel.trips SET min_pax = 1 WHERE min_pax IS NULL"))
            conn.execute(text("UPDATE we_travel.trips SET max_pax = 25 WHERE max_pax IS NULL"))
            conn.execute(text("UPDATE we_travel.trips SET duration = '4h' WHERE duration IS NULL AND (duration_days IS NULL OR duration_days <= 1)"))
    except Exception as e:
        print(f"Error running migration: {e}")

    # Make Your Own Trip (MOT): standalone-entity columns — each statement in its
    # own transaction (see mot_migrations). New child tables come from create_all.
    try:
        from .mot_migrations import run_mot_migrations
        run_mot_migrations(engine)
    except Exception as e:
        print(f"[Warning] MOT schema migration failed: {e}")

    # Auto-extract from description on startup if columns are empty or set to defaults
    try:
        with engine.connect() as conn:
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
        print(f"Error parsing metadata descriptions: {parse_err}")
        
    Base.metadata.create_all(bind=engine)

    # Client feedback 26/11 (Phase 0): users.preferences, payments.paid_at /
    # payment_link_id, bookings.balance_due_date / pax_count, payment-method
    # switches — idempotent DDL + backfills, each in its own transaction.
    try:
        from .feedback_261126_migrations import run_feedback_261126_migrations
        run_feedback_261126_migrations(engine)
    except Exception as e:
        print(f"[Warning] Feedback 26/11 schema migration failed: {e}")

    # cf261126 users: legacy "manager" role -> "staff" (Staff User), and
    # users.invite_pending for invitations. Idempotent, one transaction each.
    try:
        from .users_roles_migrations import run_users_roles_migrations
        run_users_roles_migrations(engine)
    except Exception as e:
        print(f"[Warning] cf261126 users migration failed: {e}")

    # cf261126 reports: refunds.created_at + lookup indexes for the reports.
    try:
        from .reports_migrations import run_reports_migrations
        run_reports_migrations(engine)
    except Exception as e:
        print(f"[Warning] Reports schema migration failed: {e}")

    # Form fields 01/12: one column per public form / payment form field.
    try:
        from .form_fields_migrations import run_form_fields_migrations
        run_form_fields_migrations(engine)
    except Exception as e:
        print(f"[Warning] Form fields schema migration failed: {e}")

    # Unique constraints 02/12 (client feedback 1.6): checked against the data
    # first, skipped with a warning when rows violate them; never changes rows.
    try:
        from .unique_constraints_021226 import run_unique_constraints_migrations
        run_unique_constraints_migrations(engine)
    except Exception as e:
        print(f"[Warning] Unique constraints 02/12 migration failed: {e}")

    # Client feedback 05/12 (#9/#10): repair machine-translated Trips menu URLs
    # (same idempotent step as the root main.py lifespan; logs only).
    try:
        from .cms_json_translation import run_main_menu_repair
        run_main_menu_repair()
    except Exception as e:
        print(f"[Warning] Trips menu URL repair failed: {e}")

    # SEO Management Phase 1: copy the old per-page SEO entries into seo_pages
    # once (same idempotent step as main.py).
    try:
        from .seo_pages import run_startup_import
        run_startup_import()
    except Exception as e:
        print(f"[Warning] SEO legacy import failed: {e}")

    # QA 12/12 batch 2: Trips CMS content seed (same once-only step as main.py).
    try:
        from .cms_seed_121226 import run_cms_seed_121226
        run_cms_seed_121226()
    except Exception as e:
        print(f"[Warning] Trips CMS content seed 12/12 failed: {e}")

    # Backfill latitude/longitude on destinations that predate those columns,
    # using the curated seed table. Destinations created after this point are
    # geocoded live in DestinationService.create_destination instead.
    try:
        from .data.geo_seed import lookup_geo_seed
        with engine.begin() as conn:
            rows = conn.execute(text(
                "SELECT id, name, country FROM we_travel.destinations WHERE latitude IS NULL OR longitude IS NULL"
            )).fetchall()
            for dest_id, name, country in rows:
                match = lookup_geo_seed(name, country)
                if match:
                    lat, lng = match
                    conn.execute(
                        text("UPDATE we_travel.destinations SET latitude = :lat, longitude = :lng WHERE id = :id"),
                        {"lat": lat, "lng": lng, "id": dest_id},
                    )
    except Exception as geo_err:
        print(f"[Warning] Destination geo backfill failed: {geo_err}")

    # Decoupled Forms Seeder / Migration for Trips
    try:
        from .db_config import SessionLocal
        from . import models
        import json
        
        db = SessionLocal()
        try:
            forms_data = {
                "contact": {
                    "model": models.FormContactField,
                    "fields": [
                        {"name": "firstName", "label": "First name", "field_type": "text", "required": True},
                        {"name": "lastName", "label": "Last name", "field_type": "text", "required": True},
                        {"name": "email", "label": "Email", "field_type": "email", "required": True},
                        {"name": "phone", "label": "Phone", "field_type": "tel", "required": False},
                        {"name": "destination", "label": "Destination", "field_type": "text", "required": False},
                        {"name": "groupSize", "label": "Group size", "field_type": "number", "required": False},
                        {"name": "inquiryType", "label": "Inquiry type", "field_type": "select", "required": False, "options": ["Tours", "Conferences", "Trips", "Events", "Presentations / Workshops", "Collaboration", "Other"]},
                        {"name": "message", "label": "Message", "field_type": "textarea", "required": False},
                        {"name": "language", "label": "Language", "field_type": "select", "required": False, "options": ["English", "French", "Spanish", "Portuguese"]},
                        {"name": "subscribeNewsletter", "label": "Subscribe to newsletter", "field_type": "checkbox", "required": False}
                    ]
                },
                "newsletter": {
                    "model": models.FormNewsletterField,
                    "fields": [
                        {"name": "firstName", "label": "First name", "field_type": "text", "required": True},
                        {"name": "lastName", "label": "Last name", "field_type": "text", "required": True},
                        {"name": "email", "label": "Email", "field_type": "email", "required": True},
                        {"name": "phone", "label": "Phone", "field_type": "tel", "required": False},
                        {"name": "destination", "label": "Destination", "field_type": "text", "required": True},
                        {"name": "groupSize", "label": "Group size", "field_type": "number", "required": True},
                        {"name": "inquiryType", "label": "Inquiry type", "field_type": "select", "required": True, "options": ["Newsletter Subscription", "Tour Package", "Tailor Made Tour", "Architecture Workshop", "Architecture Talk", "Other"]},
                        {"name": "message", "label": "Message", "field_type": "textarea", "required": False},
                        {"name": "subscribeNewsletter", "label": "Subscribe to newsletter", "field_type": "checkbox", "required": False},
                        {"name": "language", "label": "Language", "field_type": "select", "required": True, "options": ["English", "Spanish", "French", "Portuguese"]}
                    ]
                },
                "passport": {
                    "model": models.FormPassportField,
                    "fields": [
                        {"name": "firstName", "label": "First name", "field_type": "text", "required": True},
                        {"name": "lastName", "label": "Last name", "field_type": "text", "required": True},
                        {"name": "email", "label": "Email", "field_type": "email", "required": True},
                        {"name": "country", "label": "Country", "field_type": "text", "required": True},
                        {"name": "phone", "label": "Phone number", "field_type": "tel", "required": False},
                        {"name": "interestedIn", "label": "I'm interested in:", "field_type": "select", "required": True, "options": ["Tours", "Trips", "Student Trips", "Custom Itineraries", "Corporate Journeys", "All Architecture Programs"]}
                    ]
                },
            }
            
            for key, data in forms_data.items():
                field_model = data["model"]
                if db.query(field_model).count() == 0:
                    old_form = db.query(models.CmsForm).filter_by(form_key=key).first()
                    if old_form and old_form.fields:
                        print(f"[Lifespan] Migrating existing data for {key} form to new decoupled table...")
                        for f in old_form.fields:
                            db.add(field_model(
                                name=f.name,
                                label=f.label,
                                field_type=f.field_type,
                                required=f.required,
                                options_json=f.options_json,
                                sort_order=f.sort_order
                            ))
                        db.commit()
                    else:
                        print(f"[Lifespan] Seeding default fields for {key} form to new decoupled table...")
                        for idx, f in enumerate(data["fields"]):
                            options_json = json.dumps(f["options"]) if "options" in f else None
                            db.add(field_model(
                                name=f["name"],
                                label=f["label"],
                                field_type=f["field_type"],
                                required=f["required"],
                                options_json=options_json,
                                sort_order=idx
                            ))
                        db.commit()
        except Exception as seed_err:
            print(f"[Warning] Failed to migrate/seed decoupled CMS forms: {seed_err}")
            db.rollback()
        finally:
            db.close()
    except Exception as init_err:
        print(f"[Warning] Lifespan database session initialization failed: {init_err}")

    async def _periodic_reminder_loop():
        """Periodically sweeps 7-day pre-departure reminders and 7-day payment reminders."""
        # Initial wait of 20 seconds after app startup
        await asyncio.sleep(20)
        while True:
            try:
                from .db_config import SessionLocal
                from .services import EmailService
                db = SessionLocal()
                try:
                    EmailService.run_all_scheduled_reminders(db, target_days=7)
                finally:
                    db.close()
            except asyncio.CancelledError:
                break
            except Exception as loop_err:
                logging.getLogger("uvicorn.error").warning("[Reminder Sweep] Error running scheduled reminders: %s", loop_err)
            # Sweep every 1 hour (3600 seconds)
            await asyncio.sleep(3600)

    reminder_task = asyncio.create_task(_periodic_reminder_loop())
    yield
    reminder_task.cancel()

app = FastAPI(title="Artchitectours API", version="1.0.0", lifespan=lifespan)


_origins = list(set([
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
    "https://architectural-canvas-three.vercel.app",
    "https://artchitectours.com",
    "https://es.artchitectours.com",
    "https://fr.artchitectours.com",
    "https://3-111-170-250.sslip.io",
    *[o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()],
]))

cors_allow_all = os.getenv("CORS_ALLOW_ALL", "false").lower() in ("true", "1", "yes")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if cors_allow_all else list(_origins),
    allow_credentials=True if not cors_allow_all else False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve uploaded files
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")

# Client feedback 27/10 B1: every write on admin routers needs an Admin Portal
# login (admin / manager / staff role).
# cf261126 users (U3): reads too: a request carrying a token must come from a
# staff user, so customer / guide / supplier logins can't read admin data.
# Anonymous reads still reach the endpoint, because the public websites read
# trips, CMS pages/forms/posts, site reviews and site stats without a login
# (see staff_for_admin_api). The name _STAFF_WRITES is kept to keep this diff
# small.
from fastapi import Depends as _Depends
from .middleware.auth import staff_for_admin_api as _staff_for_admin_api
_STAFF_WRITES = [_Depends(_staff_for_admin_api)]

app.include_router(auth.router,      prefix="/api/v1/auth",       tags=["Auth"])
app.include_router(crm.router,       prefix="/api/v1",            tags=["CRM"], dependencies=_STAFF_WRITES)
app.include_router(trips.router,     prefix="/api/v1/trips",      tags=["Trips"], dependencies=_STAFF_WRITES)
app.include_router(tours.router,     prefix="/api/v1/tours",      tags=["Tours"], dependencies=_STAFF_WRITES)
app.include_router(public_tours.router, prefix="/api/v1/public/tours", tags=["Public Tours"])
app.include_router(public_destinations.router, prefix="/api/v1/public/destinations", tags=["Public Destinations"])
# SEO-12: resized/re-encoded variants of catalogue and CMS images (see routers/v1/images.py)
app.include_router(images.router, prefix="/api/v1/public/images", tags=["public-images"])
app.include_router(public_bookings.router, prefix="/api/v1/public/bookings", tags=["Public Bookings"])
app.include_router(public_settings.router, prefix="/api/v1/public/settings", tags=["Public Settings"])
# SEO Management, Phase 1: per-page metadata of the Trips and Tours sites.
from .routers.v1 import seo as seo_router
app.include_router(seo_router.public_router, prefix="/api/v1/public/seo", tags=["Public SEO"])
app.include_router(seo_router.admin_router, prefix="/api/v1/admin/seo", tags=["SEO Management"])
app.include_router(bookings.router,  prefix="/api/v1/bookings",   tags=["Bookings"], dependencies=_STAFF_WRITES)
app.include_router(payments.router,  prefix="/api/v1/payments",   tags=["Payments"])
app.include_router(payment_links.admin_router, prefix="/api/v1/payments/links", tags=["Payment Links Admin"], dependencies=_STAFF_WRITES)
app.include_router(payment_links.public_router, prefix="/api/v1/public/payment-links", tags=["Public Payment Links"])
app.include_router(suppliers.router, prefix="/api/v1/suppliers",  tags=["Suppliers"], dependencies=_STAFF_WRITES)
app.include_router(guides.router,    prefix="/api/v1/guides",     tags=["Guides"], dependencies=_STAFF_WRITES)
app.include_router(site_stats.router,prefix="/api/v1/site-stats", tags=["Site Stats"], dependencies=_STAFF_WRITES)
app.include_router(portal.router,    prefix="/api/v1/portal",     tags=["Portal"])
app.include_router(content.router,   prefix="/api/v1/cms",        tags=["CMS"], dependencies=_STAFF_WRITES)
app.include_router(ai.router,        prefix="/api/v1/ai",         tags=["AI"], dependencies=_STAFF_WRITES)
app.include_router(analytics.router, prefix="/api/v1/analytics",  tags=["Analytics"], dependencies=_STAFF_WRITES)
app.include_router(uploads.router,   prefix="/api/v1/upload",     tags=["Uploads"], dependencies=_STAFF_WRITES)
app.include_router(users.router,          prefix="/api/v1/users",           tags=["Users"])
app.include_router(network.router,         prefix="/api/v1/network",         tags=["Network"], dependencies=_STAFF_WRITES)
app.include_router(itinerary_docs.router,  prefix="/api/v1/itinerary-docs",  tags=["Itinerary Docs"])
app.include_router(library_blocks.router,  prefix="/api/v1/library-blocks",  tags=["Library Blocks"], dependencies=_STAFF_WRITES)
app.include_router(marketing.router,       prefix="/api/v1/marketing",      tags=["Marketing"], dependencies=_STAFF_WRITES)
app.include_router(site_reviews.router,    prefix="/api/v1/site-reviews",   tags=["Site Reviews"], dependencies=_STAFF_WRITES)
# Client feedback 02/11: automatic email templates (#13), PDF-download leads
# (#8/#12) and participant tasks (#4).
from .routers.v1 import email_templates as email_templates_router, leads as leads_router, participant_tasks as participant_tasks_router
from .routers.v1 import site_settings as site_settings_router
from .middleware.auth import require_staff as _require_staff
from .middleware.auth import require_master as _require_master, staff_read_master_write as _staff_read_master_write
# Admin-only routers: reads AND writes need an Admin Portal login.
_STAFF_ONLY = [_Depends(_require_staff)]
# cf261126 users (U1): Email Templates are Master User only; Site Settings are
# read by any staff page (booking / reviews settings) but written by a Master.
_MASTER_ONLY = [_Depends(_require_master)]
_SETTINGS_GUARD = [_Depends(_staff_read_master_write)]
app.include_router(email_templates_router.router, prefix="/api/v1/email-templates", tags=["Email templates"], dependencies=_MASTER_ONLY)
app.include_router(leads_router.router,           prefix="/api/v1/leads",           tags=["Leads"], dependencies=_STAFF_ONLY)
app.include_router(site_settings_router.router,   prefix="/api/v1/settings",        tags=["Site settings"], dependencies=_SETTINGS_GUARD)
app.include_router(participant_tasks_router.admin_router,  prefix="/api/v1/trips",                 tags=["Participant tasks"], dependencies=_STAFF_ONLY)
app.include_router(participant_tasks_router.public_router, prefix="/api/v1/public/participant-tasks", tags=["Participant tasks (public)"])
# QA 12/12 #1: a booking's private itinerary page (signed link from the voucher email).
from .routers.v1 import my_trip as my_trip_router
app.include_router(my_trip_router.router, prefix="/api/v1/public/my-trip", tags=["My trip (public)"])
app.include_router(resources.router,       prefix="/api/v1/resources",      tags=["Resources"], dependencies=_STAFF_WRITES)
# cf261126 reports: unified Transactions + Performance reports (staff only, read-only).
from .routers.v1 import reports as reports_router
app.include_router(reports_router.router,  prefix="/api/v1/reports",        tags=["Reports"], dependencies=_STAFF_ONLY)
app.include_router(mot.router,                                              tags=["Make Your Own Trip (MOT)"])
app.include_router(flights.router,                                          tags=["Flights (Aramix)"])
app.include_router(webhooks_router,        tags=["Webhooks"])
app.include_router(realtime_stream_router, tags=["Realtime"])


@app.get("/")
def read_root():
    return {"message": "Artchitectours API", "docs": "/docs", "version": "1.0.0"}



