import os
from dotenv import load_dotenv

# Try loading from central backend root first
central_env = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), ".env")
if os.path.exists(central_env):
    load_dotenv(central_env)
else:
    load_dotenv()
import logging
import os
logging.basicConfig(level=logging.INFO)
from typing import List, Optional
import time

from fastapi import BackgroundTasks, FastAPI, Depends, HTTPException, Header, Request, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from backend.database import init_db, get_db, SessionLocal
from . import schemas, crud, wetravel, spam_guard
from .email_service import send_welcome_email, send_inquiry_confirmation_email, send_download_email, send_team_notification
from .realtime import models as realtime_models  # noqa: F401 - registers webhook_outbox/webhook_inbox on Base
from .realtime.publisher import enqueue_and_broadcast
from .realtime.receiver import router as webhooks_router
from .realtime.stream import router as realtime_stream_router

logger = logging.getLogger(__name__)
logger.info(
    "SMTP config at startup: host=%r user=%r pass_set=%s",
    os.getenv("SMTP_HOST"), os.getenv("SMTP_USER"), bool(os.getenv("SMTP_PASS")),
)

app = FastAPI(title="Trip Service", version="1.0.0")

# Allows the frontend dev server (different origin/port) to call this API directly
# when testing trip-service standalone, outside the gateway's own auth/CORS layer.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(webhooks_router, tags=["Webhooks"])
app.include_router(realtime_stream_router, tags=["Realtime"])


@app.on_event("startup")
def startup_event():
    init_db()


def require_admin(authorization: Optional[str] = Header(None)):
    """Admin endpoints (inquiries, bookings, newsletter list, site stats) need a
    real Admin Portal login: the we_travel staff token the Admin sends. The old
    check trusted an "X-User-Roles: admin" header that anyone could set
    (client feedback 27/10 B1)."""
    from backend.we_travel_service.app.middleware.auth import staff_user_from_authorization

    if staff_user_from_authorization(authorization) is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin Portal login required")


def require_customer_login(authorization: Optional[str] = Header(None)) -> dict:
    """Trip Registration/booking requires a logged-in customer. Verifies the
    same JWT auth-service issues on /auth/login (its own security.py signs
    with JWT_SECRET/JWT_ALGORITHM env vars, HS256, payload {sub, email, roles,
    type: "access"}) — decoded independently here rather than imported, since
    services in this repo don't import each other's Python modules (they only
    share the Postgres instance), just as the raw-SQL brevo.contacts upserts
    a few lines below do the same thing for a different service's tables."""
    import jwt as pyjwt
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Login required to register for a trip")
    token = authorization.split(" ", 1)[1].strip()
    secret = os.getenv("JWT_SECRET", "super-secret-travel-os-jwt-signing-key-2026")
    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    try:
        payload = pyjwt.decode(token, secret, algorithms=[algorithm])
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session")
    if payload.get("type") != "access" or not payload.get("sub"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session")
    return payload


@app.get("/api/v1/trip/trips")
def list_trips(
    region: Optional[str] = None,
    status: Optional[str] = None,
    exclude: Optional[str] = None,
    limit: Optional[int] = None,
    db: Session = Depends(get_db),
):
    trips = crud.get_trips(db, region=region, status=status, exclude=exclude, limit=limit)
    total = crud.count_trips(db, region=region, status=status)
    return {
        "data": [crud.serialize_trip_summary(t) for t in trips],
        "meta": {"total": total, "page": 1, "limit": limit or total},
    }


@app.get("/api/v1/trip/trips/{slug}")
def get_trip(slug: str, db: Session = Depends(get_db)):
    trip = crud.get_trip_by_slug(db, slug)
    if not trip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    return crud.serialize_trip_detail(trip)


@app.post("/api/v1/trip/trips", response_model=schemas.TripSummaryResponseSchema, status_code=status.HTTP_201_CREATED)
def create_trip(
    trip_in: schemas.TripCreateSchema,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    existing = crud.get_trip_by_slug(db, trip_in.slug)
    if existing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Slug already exists")
    
    # 1. Attempt to create draft trip on WeTravel
    trip_data_for_wetravel = {
        "title": trip_in.destination,
        "start_date": trip_in.dates.split(" ")[0] if trip_in.dates else "2025-01-01"
    }
    wetravel_uuid = wetravel.create_draft_trip(trip_data_for_wetravel)

    # 2. Create the local trip with the (optional) wetravel_uuid
    trip = crud.create_trip(db, trip_in, wetravel_uuid=wetravel_uuid)
    return crud.serialize_trip_summary(trip)


@app.patch("/api/v1/trip/trips/{slug}")
def update_trip(
    slug: str,
    trip_in: schemas.TripUpdateSchema,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    trip = crud.get_trip_by_slug(db, slug)
    if not trip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    trip = crud.update_trip(db, trip, trip_in)
    return crud.serialize_trip_detail(trip)


@app.delete("/api/v1/trip/trips/{slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_trip(
    slug: str,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    trip = crud.get_trip_by_slug(db, slug)
    if not trip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    crud.delete_trip(db, trip)
    return None


@app.get("/api/v1/trip/bookings", response_model=List[schemas.BookingListItemSchema])
def list_bookings(db: Session = Depends(get_db), _=Depends(require_admin)):
    return [crud.serialize_booking(b) for b in crud.get_bookings(db)]


@app.get("/api/v1/trip/inquiries", response_model=List[schemas.InquiryListItemSchema])
def list_inquiries(contact_id: Optional[str] = None, db: Session = Depends(get_db), _=Depends(require_admin)):
    return [crud.serialize_inquiry(i) for i in crud.get_inquiries(db, contact_id=contact_id)]


@app.get("/api/v1/trip/newsletter", response_model=List[schemas.NewsletterListItemSchema])
def list_newsletter_subscriptions(db: Session = Depends(get_db), _=Depends(require_admin)):
    return [crud.serialize_newsletter_subscription(s) for s in crud.get_newsletter_subscriptions(db)]


@app.post("/api/v1/trip/bookings", response_model=schemas.BookingResponseSchema, status_code=status.HTTP_201_CREATED)
def create_booking(
    booking_in: schemas.BookingCreateSchema,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_customer_login),
):
    trip = crud.get_trip_by_slug(db, booking_in.tripSlug)
    if not trip:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    booking = crud.create_booking(db, trip, booking_in)
    enqueue_and_broadcast(db, "booking.created", {
        "id": str(booking.id), "trip_id": str(booking.trip_id),
        "full_name": booking.full_name, "email": booking.email, "travelers": booking.travelers,
    })
    return {
        "id": f"bkg_{booking.id.hex[:10]}",
        "status": "received",
        "message": "Booking request received.",
    }


def _verify_recaptcha(token: str) -> bool:
    """Checks a reCAPTCHA v2 token with Google. Without RECAPTCHA_SECRET_KEY the check is skipped."""
    secret = os.getenv("RECAPTCHA_SECRET_KEY")
    if not secret:
        logger.warning("RECAPTCHA_SECRET_KEY not set — skipping reCAPTCHA verification")
        return True
    try:
        import httpx

        res = httpx.post(
            "https://www.google.com/recaptcha/api/siteverify",
            data={"secret": secret, "response": token},
            timeout=10,
        )
        result = res.json()
    except Exception as exc:
        logger.error("reCAPTCHA verification request failed: %s", exc)
        return False
    if not result.get("success"):
        logger.info("reCAPTCHA rejected: %s", result.get("error-codes"))
    return bool(result.get("success"))


# SEO-20 anti-spam: the public inquiry endpoint had no throttling at all (tours_service's
# equivalent allows 5 per minute per IP). Same in-memory policy here; a shared store
# (Redis) is the next step if the service runs with several replicas.
_INQUIRY_RATE_WINDOW_SECONDS = 60
_INQUIRY_RATE_MAX = int(os.getenv("INQUIRY_RATE_MAX_PER_MINUTE", "5"))
_inquiry_hits: dict = {}


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _inquiry_rate_limited(client_ip: str) -> bool:
    now = time.time()
    hits = [t for t in _inquiry_hits.get(client_ip, []) if now - t < _INQUIRY_RATE_WINDOW_SECONDS]
    if len(hits) >= _INQUIRY_RATE_MAX:
        _inquiry_hits[client_ip] = hits
        return True
    hits.append(now)
    _inquiry_hits[client_ip] = hits
    if len(_inquiry_hits) > 10000:  # bounded memory
        _inquiry_hits.clear()
    return False


# cf261126 contact-data: custom CMS form fields arrive as {"fields": {key: value}}.
_MAX_FORM_FIELDS = 40


def _clean_form_fields(fields) -> dict:
    """Keep only simple key/value pairs from a public form's custom fields
    (bounded size; nested objects dropped)."""
    if not isinstance(fields, dict):
        return {}
    cleaned = {}
    for key, value in list(fields.items())[:_MAX_FORM_FIELDS]:
        key = str(key or "").strip()[:64]
        if not key or value is None or isinstance(value, dict):
            continue
        if isinstance(value, (list, tuple)):
            value = [str(v).strip()[:500] for v in value if v is not None and str(v).strip()][:50]
            if not value:
                continue
        elif isinstance(value, str):
            value = value.strip()[:2000]
            if not value:
                continue
        elif not isinstance(value, (bool, int, float)):
            continue
        cleaned[key] = value
    return cleaned


def _sync_inquiry_contact(db: Session, inquiry, inquiry_in, source: str) -> None:
    """Best-effort CRM/marketing sync shared by every lead-creating endpoint
    (contact form inquiries, email-gated PDF downloads): resolves the contact,
    adds it to the Brevo lists mapped to the inquiry type and emits the
    automation triggers. Never raises."""
    # 2. Contact identity — one call resolves/creates both the CRM
    # (we_travel.contacts) and marketing (brevo.contacts) records, linked to
    # each other. `marketing_opt_in` is only passed as True when the visitor
    # actually checked the newsletter box — never inferred from submitting
    # the form at all (see backend/brevo_services/app/identity.py docstring).
    try:
        from sqlalchemy import text
        from backend.brevo_services.app.identity import (
            append_to_text_field, inquiry_contact_data, resolve_or_create_contact,
            save_form_data, set_attribute_if_missing,
        )

        consent_source = "PDF Download Form" if source == "Trips Portal PDF Download" else "Contact Form Inquiry"
        resolved = resolve_or_create_contact(
            db,
            inquiry_in.email,
            first_name=inquiry_in.firstName,
            last_name=inquiry_in.lastName,
            phone=inquiry_in.phone or None,
            language=inquiry_in.language,
            source=source,
            # GDPR: consent only when the newsletter box was actually ticked.
            marketing_opt_in=bool(inquiry_in.subscribeNewsletter),
            consent_source=consent_source,
        )

        # cf261126 contact-data (B5): everything the form carried is saved on
        # the contact, merged — never overwriting real data with blanks, and
        # never overwriting `description` or the city with the destination.
        contact = resolved.contact
        first_touch = getattr(inquiry, "source", None) or source
        save_form_data(db, contact, inquiry_contact_data(
            inquiry_type=inquiry_in.inquiryType,
            message=inquiry_in.message,
            country=inquiry_in.country,
            city=inquiry_in.city,
            group_size=inquiry_in.groupSize,
            interests=inquiry_in.interests,
            preferred_date=inquiry_in.preferredDate,
            package_type=inquiry_in.packageType,
            duration=inquiry_in.duration,
        ), source=first_touch, context=source)
        # Form fields 01/12: the person / address / business fields stored in
        # the inquiry's own columns go on the contact too (merged).
        dob = getattr(inquiry, "date_of_birth", None)
        person = {
            "address": getattr(inquiry, "address_street", None),
            "address_number": getattr(inquiry, "address_number", None),
            "address_floor": getattr(inquiry, "address_floor", None),
            "postal_code": getattr(inquiry, "postal_code", None),
            "province": getattr(inquiry, "province", None),
            "date_of_birth": dob.isoformat() if dob else None,
            "nationality": getattr(inquiry, "nationality", None),
            "passport_number": getattr(inquiry, "passport_number", None),
            "vat_number": getattr(inquiry, "vat_number", None),
            "company": getattr(inquiry, "company", None),
            "job_title": getattr(inquiry, "profession", None),
        }
        person = {k: v for k, v in person.items() if v}
        if person:
            save_form_data(db, contact, person, source=first_touch, keep_unknown=False, context=source)
        # Admin-added CMS form fields, sent by the sites as a structured object.
        custom_fields = _clean_form_fields(getattr(inquiry_in, "fields", None))
        if custom_fields:
            # A custom newsletter/consent checkbox still only ever grants
            # consent with this form's consent source.
            save_form_data(db, contact, custom_fields, source=consent_source, context=source)
        for favourite in (inquiry_in.favorite_destinations, inquiry_in.destination):
            # The passport form sends the visitor's country as "destination".
            if favourite and favourite.strip().lower() != (inquiry_in.country or "").strip().lower():
                append_to_text_field(contact, "favorite_destinations", favourite)
        set_attribute_if_missing(contact, "tipo_de_cliente", "Viajes")
        if inquiry_in.subscribeNewsletter:
            set_attribute_if_missing(contact, "bd_newsletter", "General Updates")
        db.flush()
        contact_id_to_member = contact.id

        # ── Auto-Subscribe to Lists mapping inquiry types ──
        import json
        inq_type_input = (inquiry_in.inquiryType or "").lower()
        inquiry_type_str = "Tour Package Inquiry"
        if "workshops" in inq_type_input:
            inquiry_type_str = "Architecture Workshops"
        elif "talk" in inq_type_input:
            inquiry_type_str = "Architecture Talks"
        elif "tailor" in inq_type_input or "collaboration" in inq_type_input:
            inquiry_type_str = "Tailor-made Tours"
        elif "newsletter" in inq_type_input:
            inquiry_type_str = "Newsletter Subscription"
        elif "booking" in inq_type_input:
            inquiry_type_str = "Tour Bookings"

        lists_matching = db.execute(
            text("SELECT id, inquiry_types FROM brevo.contact_lists")
        ).fetchall()

        for list_id, inquiry_types_json in lists_matching:
            inq_list = []
            if isinstance(inquiry_types_json, str):
                try:
                    inq_list = json.loads(inquiry_types_json)
                except:
                    pass
            elif isinstance(inquiry_types_json, list):
                inq_list = inquiry_types_json

            if inquiry_type_str in inq_list:
                mem_exists = db.execute(
                    text("SELECT id FROM brevo.contact_list_memberships WHERE contact_id = :contact_id AND list_id = :list_id"),
                    {"contact_id": contact_id_to_member, "list_id": list_id}
                ).fetchone()

                if not mem_exists:
                    import uuid
                    mem_id = str(uuid.uuid4())
                    db.execute(
                        text("INSERT INTO brevo.contact_list_memberships (id, contact_id, list_id, added_at) VALUES (:id, :contact_id, :list_id, NOW())"),
                        {"id": mem_id, "contact_id": contact_id_to_member, "list_id": list_id}
                    )

        # Persist the link so a Contact's admin view can show inquiries from them.
        inquiry.brevo_contact_id = contact_id_to_member
        db.add(inquiry)
        db.commit()

        from backend.brevo_services.app import automation_bus, models as brevo_models

        # Passport registration is submitted through this same general
        # inquiry form (no dedicated subsystem — see plan Step 9/Phase 9), so
        # the minimum the marketing platform needs is a durable tag plus its
        # own trigger, distinct from a generic inquiry.
        is_passport = "passport" in (inquiry_in.inquiryType or "").lower()
        # Unique 02/12: a Club application is linked to its contact
        # (inquiry.brevo_contact_id) and tagged, so Club applicants can be
        # listed/segmented in the CRM; the 409 rule keeps it to one per email.
        is_club = crud.is_club_application(inquiry_in.inquiryType, inquiry_in.destination)
        new_tags = (["passport_member"] if is_passport else []) + (["club_applicant"] if is_club else [])
        if new_tags:
            tags = list(resolved.contact.tags or [])
            missing_tags = [t for t in new_tags if t not in tags]
            if missing_tags:
                resolved.contact.tags = tags + missing_tags
                db.commit()

        automation_bus.emit(db, brevo_models.AutomationTriggerType.INQUIRY_CREATED, contact_id_to_member)
        if is_passport:
            automation_bus.emit(db, brevo_models.AutomationTriggerType.PASSPORT_REGISTERED, contact_id_to_member)
        if inquiry_in.subscribeNewsletter:
            automation_bus.emit(db, brevo_models.AutomationTriggerType.NEWSLETTER_SUBSCRIBED, contact_id_to_member)
    except Exception as crm_err:
        db.rollback()
        print("Contact identity resolution failed in trip-service:", crm_err)



def _club_already_registered(admin: bool = False) -> HTTPException:
    """409 for a second Architecture Trips Club application of the same email.
    Public contract: {"detail": {"code": "club_already_registered", "message": ...}}.
    The admin edit form shows `detail` as text, so it gets the message only."""
    from backend.we_travel_service.app.unique_constraints_021226 import CLUB_ALREADY_REGISTERED

    detail = CLUB_ALREADY_REGISTERED["message"] if admin else dict(CLUB_ALREADY_REGISTERED)
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


@app.post("/api/v1/trip/inquiries", response_model=schemas.InquiryResponseSchema, status_code=status.HTTP_201_CREATED)
def create_inquiry(inquiry_in: schemas.InquiryCreateSchema, request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    if _inquiry_rate_limited(_client_ip(request)):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many requests. Please try again in a minute.")
    # Captcha-free bot trap: look like success, store nothing (spam_guard.py).
    bot_reason = spam_guard.is_bot_submission(inquiry_in.website, inquiry_in.formElapsedMs)
    if bot_reason:
        logger.info("Inquiry dropped as bot (%s) from %s", bot_reason, _client_ip(request))
        return {"id": "inq_received", "status": "received"}
    # Forms with the reCAPTCHA widget send a token; forms without one are unaffected.
    if inquiry_in.recaptchaToken is not None and not _verify_recaptcha(inquiry_in.recaptchaToken):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="recaptcha_failed")
    # Unique 02/12 (client feedback 1.6): one Architecture Trips Club
    # application per email (any case / blanks). Checked BEFORE anything is
    # written, so a repeat has no side effects: no inquiry, no emails, no
    # CRM/Brevo sync, no webhook. The partial unique index
    # uq_trip_inquiries_club_email_ci backs it up against simultaneous submits.
    is_club = crud.is_club_application(inquiry_in.inquiryType, inquiry_in.destination)
    if is_club and crud.club_application_for_email(db, inquiry_in.email) is not None:
        raise _club_already_registered()
    try:
        inquiry = crud.create_inquiry(db, inquiry_in, source="Trips Portal Inquiry")
    except IntegrityError as exc:
        db.rollback()
        if is_club and crud.is_club_unique_violation(exc):
            raise _club_already_registered()
        raise

    # cf261126 contact-data: keep the admin-added form fields on the inquiry
    # too, structured ({"fields": {key: value}}), not only inside the message.
    custom_fields = _clean_form_fields(inquiry_in.fields)
    if custom_fields:
        try:
            import json
            inquiry.extra_fields = json.dumps({"fields": custom_fields}, ensure_ascii=False, default=str)
            db.commit()
        except Exception as extra_err:  # noqa: BLE001
            db.rollback()
            print("Inquiry form fields not stored:", extra_err)

    # Dispatch confirmation email in the background (tours_service's inquiry
    # endpoint already does this — trip-service's never did).
    background_tasks.add_task(
        send_inquiry_confirmation_email, inquiry_in.email, inquiry_in.firstName, inquiry_in.message,
        inquiry_in.language, inquiry_in.inquiryType, inquiry_in.destination,
    )
    # Client feedback 02/11 #13: the team is notified of every new enquiry.
    background_tasks.add_task(send_team_notification, {
        "first_name": inquiry_in.firstName, "last_name": inquiry_in.lastName,
        "email": inquiry_in.email, "phone": inquiry_in.phone, "inquiry_type": inquiry_in.inquiryType,
        "destination": inquiry_in.destination, "group_size": inquiry_in.groupSize,
        "preferred_date": inquiry_in.preferredDate,
        "language": inquiry_in.language, "message": inquiry_in.message, "source": "Trips Portal Inquiry",
    }, None, is_club)

    # Notify we_travel_service (webhook) and this service's own admin UI (local SSE
    # broadcast) that a new "Get in Touch" submission arrived. we_travel_service's
    # handler is a no-op on the data side — the CRM/Brevo upsert a few lines below
    # already writes directly into we_travel.contacts/brevo.contacts since all
    # three services share this Postgres instance — it exists purely to drive the
    # live update in the WeTravel admin's contacts list.
    enqueue_and_broadcast(db, "contact.created", {
        "first_name": inquiry_in.firstName, "last_name": inquiry_in.lastName,
        "email": inquiry_in.email, "phone": inquiry_in.phone, "source": "Trips Portal Inquiry",
    }, targets={"we_travel"})

    # 1. Opt-in to newsletter if checked
    if inquiry_in.subscribeNewsletter:
        try:
            _, created = crud.create_newsletter_subscription(
                db, inquiry_in.email, first_name=inquiry_in.firstName, last_name=inquiry_in.lastName,
                language=inquiry_in.language, source=crud._inquiry_source(inquiry_in.source, "Trips Portal Inquiry"),
            )
            if created:
                background_tasks.add_task(send_welcome_email, inquiry_in.email, inquiry_in.firstName, inquiry_in.language)
        except Exception as newsletter_err:
            print("Newsletter subscription from inquiry opt-in failed:", newsletter_err)
            
    # 2. Contact identity, list memberships and automation triggers.
    _sync_inquiry_contact(db, inquiry, inquiry_in, source="Trips Portal Inquiry")

    return {"id": f"inq_{inquiry.id.hex[:10]}", "status": inquiry.status}


def _site_url(path: str = "") -> Optional[str]:
    """Public website URL (TRIPS_SITE_URL) — one rule for every service
    (we_travel_service/app/public_urls.py, QA 12/12 #1)."""
    from backend.we_travel_service.app.public_urls import site_url

    return site_url(path)


_LANG_TO_CMS = {"en": "ENG", "es": "ESP", "fr": "FRA"}


def _lead_lang(code: Optional[str], language: Optional[str]) -> str:
    raw = (code or language or "en").strip().lower()
    raw = {"english": "en", "spanish": "es", "español": "es", "french": "fr", "français": "fr",
           "eng": "en", "esp": "es", "fra": "fr"}.get(raw, raw)
    return raw[:2] if raw[:2] in ("en", "es", "fr") else "en"


def _api_public_base() -> str:
    """Public origin of this API (APP_URL) for links in emails, or "" when it
    is not configured (public_urls logs the error)."""
    from backend.we_travel_service.app.public_urls import api_base

    return api_base() or ""


def _resolve_download(db: Session, kind: str, trip_slug: Optional[str], lang: str = "en") -> dict:
    """What to deliver for an email-gated download, in the visitor's language.

    - catalogue: Admin → Content → Home page → Catalogue PDF (per language in the
      section's media_json {"pdfs": {"ENG","ESP","FRA"}}, legacy image_url = English);
      without any PDF, the catalogue page of the website.
    - programme: the trip's uploaded programme PDF for that language
      (trip_metadata.programPdfs {en,es,fr}, legacy programPdf); without one,
      the PDF generated from the trip page (we_travel /public/tours/{slug}/programme.pdf).
    Read with raw SQL — trip-service shares the Postgres instance with
    we_travel_service (same pattern as the brevo.* reads elsewhere here)."""
    import json
    from sqlalchemy import text

    if kind == "catalogue":
        row = db.execute(
            text(
                "SELECT s.image_url, s.media_json FROM we_travel.cms_sections s "
                "JOIN we_travel.cms_pages p ON p.id = s.page_id "
                "WHERE p.slug = 'home' AND s.section_key = 'catalogue_download' LIMIT 1"
            )
        ).fetchone()
        pdfs = {}
        if row and row[1]:
            try:
                pdfs = (json.loads(row[1]) or {}).get("pdfs") or {}
            except (ValueError, TypeError, AttributeError):
                pdfs = {}
        candidates = [pdfs.get(_LANG_TO_CMS[lang]), pdfs.get("ENG"), row[0] if row else None, pdfs.get("ESP"), pdfs.get("FRA")]
        pdf = next((str(c).strip() for c in candidates if c and str(c).strip()), "")
        if pdf:
            return {"url": pdf, "is_pdf": True, "title": None, "generated": False}
        return {"url": _site_url("/trips?type=catalog"), "is_pdf": False, "title": None, "generated": False}

    if not trip_slug:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="tripSlug is required")
    row = db.execute(
        text("SELECT title, trip_metadata FROM we_travel.trips WHERE slug = :slug LIMIT 1"),
        {"slug": trip_slug},
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trip not found")
    title, raw_meta = row[0], row[1]
    meta = {}
    if raw_meta:
        try:
            meta = json.loads(raw_meta) if isinstance(raw_meta, str) else dict(raw_meta)
        except Exception:
            meta = {}
    pdfs = meta.get("programPdfs") if isinstance(meta.get("programPdfs"), dict) else {}
    candidates = [pdfs.get(lang), pdfs.get("en"), meta.get("programPdf"), pdfs.get("es"), pdfs.get("fr")]
    pdf = next((str(c).strip() for c in candidates if c and str(c).strip()), "")
    if pdf:
        return {"url": pdf, "is_pdf": True, "title": title, "generated": False}
    return {
        "url": f"{_api_public_base()}/we-travel/api/v1/public/tours/{trip_slug}/programme.pdf?lang={lang}",
        "is_pdf": True,
        "title": title,
        "generated": True,
    }


_MAX_ATTACHMENT = 9 * 1024 * 1024


def _pdf_attachment(db: Session, resolved: dict, kind: str, trip_slug: Optional[str], lang: str) -> Optional[dict]:
    """The PDF as an email attachment ({filename, content_base64}), or None if it
    can't be read or is too large (the email then only carries the link)."""
    import base64
    import re
    import urllib.request

    data = None
    try:
        if resolved.get("generated") and trip_slug:
            from backend.we_travel_service.app.routers.v1.public_tours import programme_pdf_bytes
            from backend.we_travel_service.app.db_config import SessionLocal as WTSession

            wt = WTSession()
            try:
                data = programme_pdf_bytes(wt, trip_slug, lang)
            finally:
                wt.close()
        elif resolved.get("is_pdf"):
            url = resolved["url"]
            m = re.search(r"/uploads/([^?#/]+)$", url)
            local = os.path.join(os.getcwd(), "uploads", m.group(1)) if m else None
            if local and os.path.isfile(local):
                if os.path.getsize(local) <= _MAX_ATTACHMENT:
                    with open(local, "rb") as fh:
                        data = fh.read()
            else:
                req = urllib.request.Request(url, headers={"User-Agent": "artchitectours-leads"})
                with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 — URL comes from our CMS/trip record
                    data = resp.read(_MAX_ATTACHMENT + 1)
    except Exception as exc:  # noqa: BLE001
        print("Lead PDF attachment skipped:", exc)
        data = None
    if not data or len(data) > _MAX_ATTACHMENT or not data[:5].startswith(b"%PDF"):
        return None
    name = "artchitectours-catalogue" if kind == "catalogue" else f"{trip_slug or 'trip'}-programme"
    return {"filename": f"{name}-{lang}.pdf", "content_base64": base64.b64encode(data).decode("ascii")}


@app.post(
    "/api/v1/trip/leads/download",
    response_model=schemas.LeadDownloadResponseSchema,
    status_code=status.HTTP_201_CREATED,
)
def create_download_lead(
    lead_in: schemas.LeadDownloadSchema,
    request: Request,
    db: Session = Depends(get_db),
):
    """Email-gated PDF download (trips catalogue / trip programme): saves the
    visitor as a lead (source, trip/catalogue, date, language, consent), syncs the
    CRM/Brevo contact and emails the PDF (attached + link) in their language."""
    import json
    from datetime import datetime, timezone

    if lead_in.kind not in ("catalogue", "programme"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="kind must be 'catalogue' or 'programme'")
    # GDPR: the form has a required privacy-policy checkbox. Older clients that
    # don't send the field are accepted and recorded as "not captured".
    if lead_in.privacyConsent is False:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="privacy_consent_required")
    if _inquiry_rate_limited(_client_ip(request)):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many requests. Please try again in a minute.")
    if lead_in.recaptchaToken is not None and not _verify_recaptcha(lead_in.recaptchaToken):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="recaptcha_failed")

    lang = _lead_lang(lead_in.lang, lead_in.language)
    resolved = _resolve_download(db, lead_in.kind, lead_in.tripSlug, lang)
    url, is_pdf, trip_title = resolved["url"], resolved["is_pdf"], resolved["title"]
    is_catalogue = lead_in.kind == "catalogue"
    inquiry_in = schemas.InquiryCreateSchema(
        firstName=lead_in.firstName or "",
        lastName=lead_in.lastName or "",
        email=lead_in.email,
        phone="",
        destination=None if is_catalogue else trip_title,
        inquiryType="Catalogue Download" if is_catalogue else "Programme Download",
        message=(
            "Downloaded the trips catalogue."
            if is_catalogue
            else f"Downloaded the programme of {trip_title} ({_site_url(f'/trips/{lead_in.tripSlug}') or lead_in.tripSlug})."
        ),
        language={"en": "English", "es": "Spanish", "fr": "French"}[lang],
        subscribeNewsletter=lead_in.subscribeNewsletter,
        # Form fields 01/12: the privacy checkbox has its own inquiry column.
        privacyConsent=lead_in.privacyConsent,
    )
    source = "Trips Portal PDF Download"
    inquiry = crud.create_inquiry(db, inquiry_in, source=source)

    # Sent synchronously so the visitor is told the truth about the email.
    attachment = _pdf_attachment(db, resolved, lead_in.kind, lead_in.tripSlug, lang)
    email_sent = send_download_email(
        lead_in.email, lead_in.firstName, lead_in.kind, trip_title, url, is_pdf,
        lang=lang, attachment=attachment,
        trip_url=None if is_catalogue else _site_url(f"/trips/{lead_in.tripSlug}"),
    )

    # Lead details for Admin → Leads (per-trip download counts, CSV export).
    try:
        inquiry.extra_fields = json.dumps({"lead": {
            "kind": lead_in.kind,
            "tripSlug": None if is_catalogue else lead_in.tripSlug,
            "tripTitle": trip_title,
            "lang": lang,
            "privacyConsent": lead_in.privacyConsent is True,
            "consentAt": datetime.now(timezone.utc).isoformat() if lead_in.privacyConsent else None,
            "newsletter": bool(lead_in.subscribeNewsletter),
            "emailSent": bool(email_sent),
            "attached": attachment is not None,
            "pdfUrl": url,
            "pageUrl": (lead_in.pageUrl or "")[:500] or None,
        }})
        db.commit()
    except Exception as extra_err:  # noqa: BLE001
        db.rollback()
        print("Lead details not stored:", extra_err)

    enqueue_and_broadcast(db, "contact.created", {
        "first_name": inquiry_in.firstName, "last_name": inquiry_in.lastName,
        "email": inquiry_in.email, "phone": None, "source": source,
    }, targets={"we_travel"})

    if lead_in.subscribeNewsletter:
        try:
            _, created = crud.create_newsletter_subscription(
                db, lead_in.email, first_name=lead_in.firstName, last_name=lead_in.lastName,
                language=lead_in.language, source="Trips Portal PDF Download",
            )
            if created:
                send_welcome_email(lead_in.email, lead_in.firstName, lang)
        except Exception as newsletter_err:
            print("Newsletter subscription from download opt-in failed:", newsletter_err)

    _sync_inquiry_contact(db, inquiry, inquiry_in, source=source)

    return {
        "id": f"inq_{inquiry.id.hex[:10]}",
        "status": inquiry.status,
        "downloadUrl": url,
        "isPdf": is_pdf,
        "emailSent": bool(email_sent),
    }


@app.put("/api/v1/trip/inquiries/{inquiry_id}", response_model=schemas.InquiryListItemSchema)
def update_inquiry(
    inquiry_id: str,
    data: schemas.InquiryUpdateSchema,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    inquiry = crud.get_inquiry_by_id(db, inquiry_id)
    if not inquiry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inquiry not found")
    # Unique 02/12: an edit must not create a second Club application for an
    # email (new email / type / destination checked as they will be stored).
    # Edits that keep the row's Club identity (status, notes...) are never
    # blocked, even for duplicates that predate the rule.
    changes = data.model_dump(exclude_unset=True)
    new_email = changes.get("email") or inquiry.email
    new_type = changes["inquiryType"] if "inquiryType" in changes else inquiry.inquiry_type
    new_destination = changes["destination"] if "destination" in changes else inquiry.destination
    becomes_club = crud.is_club_application(new_type, new_destination)
    identity_changed = (
        not crud.is_club_application(inquiry.inquiry_type, inquiry.destination)
        or (new_email or "").strip().lower() != (inquiry.email or "").strip().lower()
    )
    if becomes_club and identity_changed and crud.club_application_for_email(
        db, new_email, exclude_id=inquiry.id
    ) is not None:
        raise _club_already_registered(admin=True)
    try:
        inquiry = crud.update_inquiry(db, inquiry, data)
    except IntegrityError as exc:
        db.rollback()
        if crud.is_club_unique_violation(exc):
            raise _club_already_registered(admin=True)
        raise

    # Keep the linked marketing/CRM Contact in sync with admin edits to the
    # inquiry. Mirrors the resolve_or_create_contact() call in create_inquiry():
    # an edit to name/email/phone/language here must not leave a stale Contact,
    # and an inquiry that was never linked (brevo_contact_id IS NULL) is
    # backfilled now. Best-effort — a CRM failure never blocks the inquiry edit.
    try:
        from backend.brevo_services.app.identity import resolve_or_create_contact

        resolved = resolve_or_create_contact(
            db,
            inquiry.email,
            first_name=inquiry.first_name,
            last_name=inquiry.last_name,
            phone=inquiry.phone,
            language=inquiry.language,
            source="Trips Portal Inquiry",
            # Only ever *grant* consent (when the newsletter box is now checked);
            # identity.resolve_or_create_contact never revokes it here.
            marketing_opt_in=True if inquiry.subscribe_newsletter else None,
            consent_source="Inquiry Edit (Admin)",
        )
        # cf261126 contact-data: the real city/country (not the destination)
        # merged onto the contact; blanks never wipe existing values.
        from backend.brevo_services.app.identity import save_form_data
        save_form_data(db, resolved.contact, {
            "country": inquiry.country,
            "city": inquiry.city,
            "group_size": inquiry.group_size,
            "interests": inquiry.interests,
        }, keep_unknown=False, context="Inquiry Edit (Admin)")
        inquiry.brevo_contact_id = resolved.contact.id
        db.add(inquiry)
        db.commit()
        db.refresh(inquiry)
    except Exception as sync_err:
        db.rollback()
        print("Contact sync after inquiry update failed in trip-service:", sync_err)

    return crud.serialize_inquiry(inquiry)


@app.delete("/api/v1/trip/inquiries/{inquiry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_inquiry(
    inquiry_id: str,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    inquiry = crud.get_inquiry_by_id(db, inquiry_id)
    if not inquiry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inquiry not found")
    crud.delete_inquiry(db, inquiry)
    return None


@app.post("/api/v1/trip/newsletter", response_model=schemas.NewsletterResponseSchema, status_code=status.HTTP_201_CREATED)
def subscribe_newsletter(
    newsletter_in: schemas.NewsletterCreateSchema,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    _, created = crud.create_newsletter_subscription(
        db, newsletter_in.email, first_name=newsletter_in.firstName, last_name=newsletter_in.lastName,
        language=newsletter_in.language, source=crud._inquiry_source(newsletter_in.source, "Newsletter form"),
    )

    # Contact identity — submitting this form IS the explicit consent signal,
    # so marketing_opt_in=True is correct here (unlike the general inquiry
    # form, where it's only True if the newsletter checkbox was ticked).
    # Also resolves/creates the matching we_travel.contacts CRM lead, which
    # standalone newsletter signups (not tied to an inquiry) never did before.
    try:
        from backend.brevo_services.app.identity import resolve_or_create_contact

        resolved = resolve_or_create_contact(
            db,
            newsletter_in.email,
            source="Trips Portal Newsletter",
            attributes={"bd_newsletter": "General Updates"},
            marketing_opt_in=True,
            consent_source="Newsletter Signup",
        )
        db.commit()

        from backend.brevo_services.app import automation_bus, models as brevo_models
        automation_bus.emit(db, brevo_models.AutomationTriggerType.NEWSLETTER_SUBSCRIBED, resolved.contact.id)
    except Exception as crm_err:
        db.rollback()
        print("Contact identity resolution failed for newsletter subscribe:", crm_err)

    if created:
        # Sent in the background so the request doesn't wait on outbound SMTP;
        # failures are logged inside send_welcome_email and never surface here.
        background_tasks.add_task(send_welcome_email, newsletter_in.email)
    return {"status": "subscribed"}


@app.get("/api/v1/trip/site-stats", response_model=schemas.SiteStatsResponseSchema)
def get_trip_site_stats(db: Session = Depends(get_db)):
    return crud.get_site_stats(db)


@app.put("/api/v1/trip/site-stats", response_model=schemas.SiteStatsResponseSchema)
def update_trip_site_stats(data: schemas.SiteStatsUpdateSchema, db: Session = Depends(get_db), _=Depends(require_admin)):
    result = crud.update_site_stats(db, data)
    enqueue_and_broadcast(db, "stats.updated", {"source": "trip"})
    return result
