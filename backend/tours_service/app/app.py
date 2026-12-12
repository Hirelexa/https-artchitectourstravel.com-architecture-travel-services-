import time
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile, BackgroundTasks
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from . import crud, schemas, models
from .config import settings
from .db_config import Base, engine, get_db
from .services.email import send_inquiry_confirmation_email
from .realtime import models as realtime_models  # noqa: F401 - registers webhook_outbox/webhook_inbox on Base
from .realtime.publisher import enqueue_and_broadcast
from .realtime.receiver import router as webhooks_router
from .realtime.stream import router as realtime_stream_router

def normalize_lang_code(lang: str | None) -> str:
    if not lang:
        return "ENG"
    lang_clean = lang.strip().lower()
    mapping = {
        "en": "ENG",
        "eng": "ENG",
        "english": "ENG",
        "es": "ESP",
        "esp": "ESP",
        "spanish": "ESP",
        "fr": "FRA",
        "fra": "FRA",
        "french": "FRA",
        "pt": "PORT",
        "port": "PORT",
        "portuguese": "PORT",
        "ca": "CAT",
        "cat": "CAT",
        "catalan": "CAT"
    }
    return mapping.get(lang_clean, "ENG")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # create_all only creates missing tables, not missing columns on tables that
    # already existed before a model field was added — same schema-drift pattern
    # already handled this way in we_travel_service/app/app.py and root main.py.
    from sqlalchemy import text
    # per_statement: each statement commits on its own, so one failure can't
    # roll back the others (audit 30/11); failures are logged.
    try:
        from backend.we_travel_service.app.startup_migrations import per_statement
    except ImportError:  # run on its own (tests: pythonpath = tours_service)
        def per_statement(eng, _label):
            return eng.begin()
    try:
        with per_statement(engine, "tours startup migration") as conn:
            conn.execute(text("ALTER TABLE tours.testimonials ADD COLUMN IF NOT EXISTS language VARCHAR(10) NOT NULL DEFAULT 'ENG'"))
            conn.execute(text("ALTER TABLE tours.cms_section_translations ADD COLUMN IF NOT EXISTS image_url VARCHAR(1000) NULL"))
            conn.execute(text("ALTER TABLE tours.cms_section_item_translations ADD COLUMN IF NOT EXISTS image_url VARCHAR(1000) NULL"))
            # Tour lock/unlock and pricing fields
            conn.execute(text("ALTER TABLE tours.destinations ADD COLUMN IF NOT EXISTS is_bookable BOOLEAN NOT NULL DEFAULT TRUE"))
            conn.execute(text("ALTER TABLE tours.destinations ADD COLUMN IF NOT EXISTS vat_rate FLOAT NOT NULL DEFAULT 0.0"))
            conn.execute(text("ALTER TABLE tours.destinations ADD COLUMN IF NOT EXISTS base_price_4h FLOAT NOT NULL DEFAULT 350.0"))
            conn.execute(text("ALTER TABLE tours.destinations ADD COLUMN IF NOT EXISTS base_price_8h FLOAT NOT NULL DEFAULT 700.0"))
            # Set 21% VAT for Spain destinations
            conn.execute(text("UPDATE tours.destinations SET vat_rate = 21.0 WHERE country_id IN (SELECT id FROM tours.countries WHERE LOWER(name) = 'spain')"))
    except Exception as e:
        print(f"[Warning] DDL migration for translation tables failed: {e}")
    # cf261126 contact-data: inquiries keep the visitor's language and the
    # structured extra data (own transaction so it never blocks the above).
    try:
        with per_statement(engine, "tours startup migration (contact-data)") as conn:
            conn.execute(text("ALTER TABLE tours.inquiries ADD COLUMN IF NOT EXISTS language VARCHAR(30)"))
            conn.execute(text("ALTER TABLE tours.inquiries ADD COLUMN IF NOT EXISTS extra_fields TEXT"))
    except Exception as e:
        print(f"[Warning] DDL migration for tours.inquiries (contact-data) failed: {e}")
    Base.metadata.create_all(bind=engine)
    
    # Migrate existing sections and items to translation child tables
    try:
        from sqlalchemy.orm import sessionmaker
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        db = SessionLocal()
        try:
            # 1. Migrate sections
            sections = db.query(models.CmsSection).all()
            for sec in sections:
                trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language="ENG").first()
                if not trans:
                    trans = models.CmsSectionTranslation(
                        section_id=sec.id,
                        language="ENG",
                        title=sec.title,
                        subtitle=sec.subtitle,
                        body=sec.body,
                        image_url=sec.image_url
                    )
                    db.add(trans)
                else:
                    if trans.image_url is None and sec.image_url is not None:
                        trans.image_url = sec.image_url
            # 2. Migrate section items
            items = db.query(models.CmsSectionItem).all()
            for item in items:
                trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language="ENG").first()
                if not trans:
                    trans = models.CmsSectionItemTranslation(
                        item_id=item.id,
                        language="ENG",
                        title=item.title,
                        subtitle=item.subtitle,
                        body=item.body,
                        image_url=item.image_url,
                        link_url=item.link_url
                    )
                    db.add(trans)
                else:
                    if trans.image_url is None and item.image_url is not None:
                        trans.image_url = item.image_url
                    if trans.link_url is None and item.link_url is not None:
                        trans.link_url = item.link_url
            db.commit()
        except Exception as e:
            db.rollback()
            print(f"[Warning] Failed to migrate CMS translations: {e}")
        finally:
            db.close()

        # 3. Migrate and Seed decoupled CMS forms if empty
        try:
            db = SessionLocal()
            forms_data = {
                "contact": {
                    "model": models.FormContactField,
                    "title": "Contact Form",
                    "fields": [
                        {"name": "firstName", "label": "First name", "field_type": "text", "required": True},
                        {"name": "lastName", "label": "Last name", "field_type": "text", "required": True},
                        {"name": "email", "label": "Email", "field_type": "email", "required": True},
                        {"name": "phone", "label": "Phone", "field_type": "tel", "required": False},
                        {"name": "destination", "label": "Destination", "field_type": "text", "required": True},
                        {"name": "groupSize", "label": "Group size", "field_type": "number", "required": True},
                        {"name": "inquiryType", "label": "Inquiry type", "field_type": "select", "required": False, "options": ["Tours", "Conferences", "Trips", "Events", "Presentations and workshops", "Collaboration", "Other"]},
                        {"name": "message", "label": "Message", "field_type": "textarea", "required": False},
                        {"name": "subscribeNewsletter", "label": "Newsletter", "field_type": "checkbox", "required": False},
                        {"name": "language", "label": "Language", "field_type": "select", "required": False, "options": ["ENG", "ESP", "FRA", "PORT", "CAT"]}
                    ]
                },
                "newsletter": {
                    "model": models.FormNewsletterField,
                    "title": "Newsletter Subscription Form",
                    "fields": [
                        {"name": "firstName", "label": "Name", "field_type": "text", "required": True},
                        {"name": "lastName", "label": "Last name", "field_type": "text", "required": True},
                        {"name": "email", "label": "Email", "field_type": "email", "required": True},
                        {"name": "phone", "label": "Phone", "field_type": "tel", "required": False},
                        {"name": "destination", "label": "Destination", "field_type": "text", "required": True},
                        {"name": "groupSize", "label": "Group size", "field_type": "number", "required": True},
                        {"name": "interests", "label": "Interests", "field_type": "text", "required": False},
                        {"name": "language", "label": "Language", "field_type": "select", "required": True, "options": ["English", "Spanish", "French", "Portuguese", "Other"]},
                        {"name": "country", "label": "Your country", "field_type": "text", "required": False},
                        {"name": "favorite_destinations", "label": "Favorite destinations", "field_type": "text", "required": False},
                        {"name": "message", "label": "Message", "field_type": "textarea", "required": False}
                    ]
                },
                "tailor-made": {
                    "model": models.FormTailorMadeField,
                    "title": "Tailor Made Tours Form",
                    "fields": [
                        {"name": "firstName", "label": "First name", "field_type": "text", "required": True},
                        {"name": "lastName", "label": "Last name", "field_type": "text", "required": True},
                        {"name": "email", "label": "Email", "field_type": "email", "required": True},
                        {"name": "phone", "label": "Phone", "field_type": "tel", "required": False},
                        {"name": "destination", "label": "City / destination", "field_type": "text", "required": True},
                        {"name": "groupSize", "label": "Group size", "field_type": "number", "required": True},
                        {"name": "date", "label": "Date", "field_type": "date", "required": False},
                        {"name": "duration", "label": "Duration (hours / days)", "field_type": "text", "required": False},
                        {"name": "interests", "label": "Interests (contemporary, modernism, urbanism, landscape, interiors...)", "field_type": "text", "required": False},
                        {"name": "message", "label": "Message", "field_type": "textarea", "required": False},
                        {"name": "subscribeNewsletter", "label": "Newsletter", "field_type": "select", "required": True, "options": ["Yes, I want to subscribe", "No"]},
                        {"name": "language", "label": "Language", "field_type": "select", "required": True, "options": ["English", "Spanish", "French", "Portuguese", "Other"]}
                    ]
                },
                "tour-package": {
                    "model": models.FormTourPackageField,
                    "title": "Tour Packages Form",
                    "fields": [
                        {"name": "firstName", "label": "First name", "field_type": "text", "required": True},
                        {"name": "lastName", "label": "Last name", "field_type": "text", "required": True},
                        {"name": "email", "label": "Email", "field_type": "email", "required": True},
                        {"name": "phone", "label": "Phone", "field_type": "tel", "required": False},
                        {"name": "destination", "label": "City / destination", "field_type": "text", "required": True},
                        {"name": "groupSize", "label": "Group size", "field_type": "number", "required": True},
                        {"name": "packageType", "label": "Package (4h / 8h / 2d / 3d)", "field_type": "text", "required": True},
                        {"name": "date", "label": "Preferred date", "field_type": "date", "required": False},
                        {"name": "message", "label": "Anything else?", "field_type": "textarea", "required": False},
                        {"name": "subscribeNewsletter", "label": "Newsletter", "field_type": "select", "required": True, "options": ["Yes, I want to subscribe", "No"]},
                        {"name": "language", "label": "Language", "field_type": "select", "required": True, "options": ["English", "Spanish", "French", "Portuguese", "Other"]}
                    ]
                },
                "workshop": {
                    "model": models.FormWorkshopField,
                    "title": "Workshops Form",
                    "fields": [
                        {"name": "firstName", "label": "First name", "field_type": "text", "required": True},
                        {"name": "lastName", "label": "Last name", "field_type": "text", "required": True},
                        {"name": "email", "label": "Email", "field_type": "email", "required": True},
                        {"name": "phone", "label": "Phone", "field_type": "tel", "required": False},
                        {"name": "destination", "label": "City / destination", "field_type": "text", "required": True},
                        {"name": "groupSize", "label": "Group size", "field_type": "number", "required": True},
                        {"name": "date", "label": "Date", "field_type": "date", "required": False},
                        {"name": "duration", "label": "Duration (4h / 2-3 days)", "field_type": "text", "required": False},
                        {"name": "message", "label": "Message", "field_type": "textarea", "required": False},
                        {"name": "subscribeNewsletter", "label": "Newsletter", "field_type": "select", "required": True, "options": ["Yes, I want to subscribe", "No"]},
                        {"name": "language", "label": "Language", "field_type": "select", "required": True, "options": ["English", "Spanish", "French", "Portuguese", "Other"]}
                    ]
                },
                "talk": {
                    "model": models.FormTalkField,
                    "title": "Talks Form",
                    "fields": [
                        {"name": "firstName", "label": "First name", "field_type": "text", "required": True},
                        {"name": "lastName", "label": "Last name", "field_type": "text", "required": True},
                        {"name": "email", "label": "Email", "field_type": "email", "required": True},
                        {"name": "phone", "label": "Phone", "field_type": "tel", "required": False},
                        {"name": "destination", "label": "City / destination", "field_type": "text", "required": True},
                        {"name": "groupSize", "label": "Group size", "field_type": "number", "required": True},
                        {"name": "date", "label": "Date", "field_type": "date", "required": False},
                        {"name": "duration", "label": "Duration (4h / 2-3 days)", "field_type": "text", "required": False},
                        {"name": "message", "label": "Topic / message", "field_type": "textarea", "required": False},
                        {"name": "subscribeNewsletter", "label": "Newsletter", "field_type": "select", "required": True, "options": ["Yes, I want to subscribe", "No"]},
                        {"name": "language", "label": "Language", "field_type": "select", "required": True, "options": ["English", "Spanish", "French", "Portuguese", "Other"]}
                    ]
                }
            }
            import json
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
        except Exception as e:
            print(f"[Warning] Failed to migrate/seed decoupled CMS forms: {e}")
        finally:
            db.close()

        # 4. Ensure Tours CMS sections and default copy are seeded
        try:
            db = SessionLocal()
            from .seed_cms_content import seed_tours_cms
            seed_tours_cms(db)
            # Client feedback 2/12: shared city-page blocks (idempotent).
            from .city_shared_blocks import seed_city_shared_blocks
            seed_city_shared_blocks(db)
        except Exception as e:
            print(f"[Warning] Failed to seed Tours CMS sections: {e}")
        finally:
            db.close()
    except Exception as e:
        print(f"[Warning] Failed to initialize CMS translation migration: {e}")

    yield


app = FastAPI(title="Artchitectours API", version="1.0.0", lifespan=lifespan)

# Client feedback 27/10 B1: every write needs an Admin Portal login (the
# we_travel staff token the Admin already sends). Only the public contact form
# and the signed webhook stay open. Registered before CORS so CORS stays the
# outermost layer (refusals still carry CORS headers; pre-flights untouched).
_TOURS_PUBLIC_WRITES = {("POST", "/api/inquiries"), ("POST", "/webhooks/incoming")}


@app.middleware("http")
async def _staff_only_writes(request: Request, call_next):
    if request.method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
        path = request.scope.get("path", "")
        root = request.scope.get("root_path", "") or ""
        if root and path.startswith(root):
            path = path[len(root):]
        if (request.method.upper(), path.rstrip("/") or "/") not in _TOURS_PUBLIC_WRITES:
            from starlette.concurrency import run_in_threadpool
            from fastapi.responses import JSONResponse as _JSON
            from backend.we_travel_service.app.middleware.auth import staff_user_from_authorization

            user = await run_in_threadpool(staff_user_from_authorization, request.headers.get("authorization"))
            if user is None:
                return _JSON(status_code=401, content={"detail": "Admin Portal login required"})
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    fields: dict[str, str] = {}
    for error in exc.errors():
        loc = [part for part in error["loc"] if part != "body"]
        field_name = str(loc[-1]) if loc else "body"
        fields[field_name] = error["msg"]
    return JSONResponse(status_code=400, content={"error": "Validation failed", "fields": fields})


class RateLimitExceeded(Exception):
    pass


@app.exception_handler(RateLimitExceeded)
async def rate_limit_exception_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(status_code=429, content={"error": "Too many requests, please try again later"})


_inquiry_hits: dict[str, list[float]] = defaultdict(list)


def rate_limit_inquiries(request: Request) -> None:
    client_ip = request.client.host if request.client else "unknown"
    now = time.time()
    window = settings.inquiry_rate_limit_window_seconds
    max_hits = settings.inquiry_rate_limit_max
    hits = _inquiry_hits[client_ip]
    hits[:] = [t for t in hits if now - t < window]
    if len(hits) >= max_hits:
        raise RateLimitExceeded()
    hits.append(now)


def _split_csv(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


app.include_router(webhooks_router, tags=["Webhooks"])
app.include_router(realtime_stream_router, tags=["Realtime"])


@app.get("/health")
def health_check():
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Destinations
# ---------------------------------------------------------------------------


@app.get("/api/destinations", response_model=schemas.DestinationListResponse)
def list_destinations(
    q: str | None = None,
    country: str | None = None,
    region: str | None = None,
    slugs: str | None = None,
    exclude: str | None = None,
    limit: int | None = None,
    page: int | None = None,
    db: Session = Depends(get_db),
):
    items, total, page, limit = crud.list_destinations(
        db,
        q=q,
        country=country,
        region=region,
        slugs=_split_csv(slugs),
        exclude=exclude,
        limit=limit,
        page=page,
    )
    return {
        "data": [crud.destination_to_out(item) for item in items],
        "meta": {"total": total, "page": page, "limit": limit},
    }


@app.get("/api/destinations/regions", response_model=schemas.RegionsResponse)
def list_regions(db: Session = Depends(get_db)):
    return {"data": crud.list_regions_with_counts(db)}


@app.get(
    "/api/destinations/{slug}",
    response_model=schemas.DestinationOut,
    responses={404: {"model": schemas.ErrorResponse}},
)
def get_destination(slug: str, db: Session = Depends(get_db)):
    destination = crud.get_destination_by_slug(db, slug)
    if destination is None:
        return JSONResponse(status_code=404, content={"error": "Destination not found"})
    return crud.destination_to_out(destination)


# ---------------------------------------------------------------------------
# Tour packages
# ---------------------------------------------------------------------------


@app.get("/api/tour-packages", response_model=schemas.TourPackagesResponse)
def list_tour_packages(lang: str | None = None, db: Session = Depends(get_db)):
    packages = crud.list_tour_packages(db)
    data = [crud.tour_package_to_out(p) for p in packages]
    if lang:
        from backend.we_travel_service.app.utils.translator import translate_tour_package
        data = [translate_tour_package(db, item, lang) for item in data]
    return {"data": data}


@app.post("/api/tour-packages", response_model=schemas.TourPackageOut, status_code=201)
def create_tour_package(package_in: schemas.TourPackageCreate, db: Session = Depends(get_db)):
    p = crud.create_tour_package(db, package_in)
    enqueue_and_broadcast(db, "tour_package.created", {"id": p.id, "title": p.title})
    return crud.tour_package_to_out(p)


@app.put("/api/tour-packages/{package_id}", response_model=schemas.TourPackageOut)
def update_tour_package(package_id: int, package_in: schemas.TourPackageUpdate, db: Session = Depends(get_db)):
    p = db.query(models.TourPackage).filter(models.TourPackage.id == package_id).first()
    if p is None:
        return JSONResponse(status_code=404, content={"error": "Tour package not found"})
    updated = crud.update_tour_package(db, p, package_in)
    enqueue_and_broadcast(db, "tour_package.updated", {"id": updated.id, "title": updated.title})
    return crud.tour_package_to_out(updated)


@app.delete("/api/tour-packages/{package_id}", status_code=204)
def delete_tour_package(package_id: int, db: Session = Depends(get_db)):
    p = db.query(models.TourPackage).filter(models.TourPackage.id == package_id).first()
    if p is None:
        return JSONResponse(status_code=404, content={"error": "Tour package not found"})
    deleted_id = p.id
    crud.delete_tour_package(db, p)
    enqueue_and_broadcast(db, "tour_package.deleted", {"id": deleted_id})
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------


@app.get("/api/reviews", response_model=schemas.ReviewsResponse)
def list_reviews(context: str | None = None, limit: int | None = None, lang: str | None = None, db: Session = Depends(get_db)):
    items, total = crud.list_reviews(db, context=context, limit=limit)
    data = [crud.review_to_out(item) for item in items]
    if lang:
        from backend.we_travel_service.app.utils.translator import translate_review
        data = [translate_review(db, item, lang) for item in data]
    return {"data": data, "meta": {"total": total}}


@app.post("/api/reviews", response_model=schemas.ReviewOut, status_code=201)
def create_review(review_in: schemas.ReviewCreate, db: Session = Depends(get_db)):
    r = crud.create_review(db, review_in)
    enqueue_and_broadcast(db, "review.created", {"id": r.id, "context_type": r.context_type, "author_name": r.author_name})
    return crud.review_to_out(r)


@app.put("/api/reviews/{review_id}", response_model=schemas.ReviewOut)
def update_review(review_id: int, review_in: schemas.ReviewUpdate, db: Session = Depends(get_db)):
    r = db.query(models.Review).filter(models.Review.id == review_id).first()
    if r is None:
        return JSONResponse(status_code=404, content={"error": "Review not found"})
    updated = crud.update_review(db, r, review_in)
    enqueue_and_broadcast(db, "review.updated", {"id": updated.id, "context_type": updated.context_type, "author_name": updated.author_name})
    return crud.review_to_out(updated)


@app.delete("/api/reviews/{review_id}", status_code=204)
def delete_review(review_id: int, db: Session = Depends(get_db)):
    r = db.query(models.Review).filter(models.Review.id == review_id).first()
    if r is None:
        return JSONResponse(status_code=404, content={"error": "Review not found"})
    deleted_id = r.id
    crud.delete_review(db, r)
    enqueue_and_broadcast(db, "review.deleted", {"id": deleted_id})
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Testimonials
# ---------------------------------------------------------------------------


@app.get("/api/testimonials", response_model=schemas.TestimonialsResponse)
def list_testimonials(tag: str | None = None, limit: int | None = None, lang: str | None = None, db: Session = Depends(get_db)):
    normalized_lang = normalize_lang_code(lang)
    items = crud.list_testimonials(db, tag=tag, limit=limit, lang=normalized_lang)
    return {"data": [crud.testimonial_to_out(item) for item in items]}


@app.post("/api/testimonials", response_model=schemas.TestimonialOut, status_code=201)
def create_testimonial(testimonial_in: schemas.TestimonialCreate, db: Session = Depends(get_db)):
    t = crud.create_testimonial(db, testimonial_in)
    enqueue_and_broadcast(db, "testimonial.created", {"id": t.id, "author_name": t.author_name})
    return crud.testimonial_to_out(t)


@app.put("/api/testimonials/{testimonial_id}", response_model=schemas.TestimonialOut)
def update_testimonial(testimonial_id: int, testimonial_in: schemas.TestimonialUpdate, db: Session = Depends(get_db)):
    t = db.query(models.Testimonial).filter(models.Testimonial.id == testimonial_id).first()
    if t is None:
        return JSONResponse(status_code=404, content={"error": "Testimonial not found"})
    updated = crud.update_testimonial(db, t, testimonial_in)
    enqueue_and_broadcast(db, "testimonial.updated", {"id": updated.id, "author_name": updated.author_name})
    return crud.testimonial_to_out(updated)


@app.delete("/api/testimonials/{testimonial_id}", status_code=204)
def delete_testimonial(testimonial_id: int, db: Session = Depends(get_db)):
    t = db.query(models.Testimonial).filter(models.Testimonial.id == testimonial_id).first()
    if t is None:
        return JSONResponse(status_code=404, content={"error": "Testimonial not found"})
    deleted_id = t.id
    crud.delete_testimonial(db, t)
    enqueue_and_broadcast(db, "testimonial.deleted", {"id": deleted_id})
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Blog posts
# ---------------------------------------------------------------------------


@app.get("/api/blog-posts", response_model=schemas.BlogPostsResponse)
def list_blog_posts(limit: int | None = None, tag: str | None = None, lang: str | None = None, db: Session = Depends(get_db)):
    items, total = crud.list_blog_posts(db, tag=tag, limit=limit)
    data = [crud.blog_post_to_out(item) for item in items]
    if lang:
        from backend.we_travel_service.app.utils.translator import translate_blog_post
        data = [translate_blog_post(db, item, lang) for item in data]
    return {"data": data, "meta": {"total": total}}


@app.post("/api/blog-posts", response_model=schemas.BlogPostOut, status_code=201)
def create_blog_post(post_in: schemas.BlogPostCreate, db: Session = Depends(get_db)):
    post = crud.create_blog_post(db, post_in)
    enqueue_and_broadcast(db, "blog_post.created", {"id": post.id, "title": post.title})
    return crud.blog_post_to_out(post)


@app.put("/api/blog-posts/{post_id}", response_model=schemas.BlogPostOut)
def update_blog_post(post_id: int, post_in: schemas.BlogPostUpdate, db: Session = Depends(get_db)):
    post = db.query(models.BlogPost).filter(models.BlogPost.id == post_id).first()
    if post is None:
        return JSONResponse(status_code=404, content={"error": "Blog post not found"})
    updated = crud.update_blog_post(db, post, post_in)
    enqueue_and_broadcast(db, "blog_post.updated", {"id": updated.id, "title": updated.title})
    return crud.blog_post_to_out(updated)


@app.delete("/api/blog-posts/{post_id}", status_code=204)
def delete_blog_post(post_id: int, db: Session = Depends(get_db)):
    post = db.query(models.BlogPost).filter(models.BlogPost.id == post_id).first()
    if post is None:
        return JSONResponse(status_code=404, content={"error": "Blog post not found"})
    deleted_id = post.id
    crud.delete_blog_post(db, post)
    enqueue_and_broadcast(db, "blog_post.deleted", {"id": deleted_id})
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# News
# ---------------------------------------------------------------------------


@app.get("/api/news", response_model=schemas.NewsResponse)
def list_news(limit: int | None = None, lang: str | None = None, db: Session = Depends(get_db)):
    items = crud.list_news(db, limit=limit)
    data = [crud.news_article_to_out(item) for item in items]
    if lang:
        from backend.we_travel_service.app.utils.translator import translate_news_article
        data = [translate_news_article(db, item, lang) for item in data]
    return {"data": data}


@app.post("/api/news", response_model=schemas.NewsArticleOut, status_code=201)
def create_news(news_in: schemas.NewsArticleCreate, db: Session = Depends(get_db)):
    article = crud.create_news_article(db, news_in)
    enqueue_and_broadcast(db, "news.created", {"id": article.id, "title": article.title})
    return crud.news_article_to_out(article)


@app.put("/api/news/{news_id}", response_model=schemas.NewsArticleOut)
def update_news(news_id: int, news_in: schemas.NewsArticleUpdate, db: Session = Depends(get_db)):
    article = db.query(models.NewsArticle).filter(models.NewsArticle.id == news_id).first()
    if article is None:
        return JSONResponse(status_code=404, content={"error": "News article not found"})
    updated = crud.update_news_article(db, article, news_in)
    enqueue_and_broadcast(db, "news.updated", {"id": updated.id, "title": updated.title})
    return crud.news_article_to_out(updated)


@app.delete("/api/news/{news_id}", status_code=204)
def delete_news(news_id: int, db: Session = Depends(get_db)):
    article = db.query(models.NewsArticle).filter(models.NewsArticle.id == news_id).first()
    if article is None:
        return JSONResponse(status_code=404, content={"error": "News article not found"})
    deleted_id = article.id
    crud.delete_news_article(db, article)
    enqueue_and_broadcast(db, "news.deleted", {"id": deleted_id})
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Events info
# ---------------------------------------------------------------------------


@app.get("/api/events-info", response_model=schemas.EventsInfoResponse)
def get_events_info(lang: str | None = None, db: Session = Depends(get_db)):
    normalized_lang = normalize_lang_code(lang)
    return crud.get_events_info(db, lang=normalized_lang)


# Event Categories CRUD
@app.get("/api/event-categories", response_model=schemas.EventCategoryListResponse)
def list_event_categories(lang: str | None = None, db: Session = Depends(get_db)):
    normalized_lang = normalize_lang_code(lang)
    items = db.query(models.EventCategory).filter(models.EventCategory.language == normalized_lang).order_by(models.EventCategory.sort_order).all()
    return {"data": items}


@app.post("/api/event-categories", response_model=schemas.EventCategoryDetailOut, status_code=201)
def create_event_category(cat_in: schemas.EventCategoryCreate, db: Session = Depends(get_db)):
    return crud.create_event_category(db, cat_in)


@app.put("/api/event-categories/{category_id}", response_model=schemas.EventCategoryDetailOut)
def update_event_category(category_id: int, cat_in: schemas.EventCategoryUpdate, db: Session = Depends(get_db)):
    cat = db.query(models.EventCategory).filter(models.EventCategory.id == category_id).first()
    if cat is None:
        return JSONResponse(status_code=404, content={"error": "Event category not found"})
    return crud.update_event_category(db, cat, cat_in)


@app.delete("/api/event-categories/{category_id}", status_code=204)
def delete_event_category(category_id: int, db: Session = Depends(get_db)):
    cat = db.query(models.EventCategory).filter(models.EventCategory.id == category_id).first()
    if cat is None:
        return JSONResponse(status_code=404, content={"error": "Event category not found"})
    crud.delete_event_category(db, cat)
    return Response(status_code=204)


# Event Offers CRUD
@app.get("/api/event-offers", response_model=schemas.EventOfferListResponse)
def list_event_offers(lang: str | None = None, db: Session = Depends(get_db)):
    normalized_lang = normalize_lang_code(lang)
    items = db.query(models.EventOffer).filter(models.EventOffer.language == normalized_lang).order_by(models.EventOffer.sort_order).all()
    return {"data": items}


@app.post("/api/event-offers", response_model=schemas.EventOfferDetailOut, status_code=201)
def create_event_offer(offer_in: schemas.EventOfferCreate, db: Session = Depends(get_db)):
    offer = crud.create_event_offer(db, offer_in)
    enqueue_and_broadcast(db, "event_offer.created", {"id": offer.id, "title": offer.title})
    return offer


@app.put("/api/event-offers/{offer_id}", response_model=schemas.EventOfferDetailOut)
def update_event_offer(offer_id: int, offer_in: schemas.EventOfferUpdate, db: Session = Depends(get_db)):
    offer = db.query(models.EventOffer).filter(models.EventOffer.id == offer_id).first()
    if offer is None:
        return JSONResponse(status_code=404, content={"error": "Event offer not found"})
    updated = crud.update_event_offer(db, offer, offer_in)
    enqueue_and_broadcast(db, "event_offer.updated", {"id": updated.id, "title": updated.title})
    return updated


@app.delete("/api/event-offers/{offer_id}", status_code=204)
def delete_event_offer(offer_id: int, db: Session = Depends(get_db)):
    offer = db.query(models.EventOffer).filter(models.EventOffer.id == offer_id).first()
    if offer is None:
        return JSONResponse(status_code=404, content={"error": "Event offer not found"})
    deleted_id = offer.id
    crud.delete_event_offer(db, offer)
    enqueue_and_broadcast(db, "event_offer.deleted", {"id": deleted_id})
    return Response(status_code=204)


# Event Process Steps CRUD
@app.get("/api/event-process-steps", response_model=schemas.EventProcessStepListResponse)
def list_event_process_steps(lang: str | None = None, db: Session = Depends(get_db)):
    normalized_lang = normalize_lang_code(lang)
    items = db.query(models.EventProcessStep).filter(models.EventProcessStep.language == normalized_lang).order_by(models.EventProcessStep.sort_order).all()
    return {"data": items}


@app.post("/api/event-process-steps", response_model=schemas.EventProcessStepDetailOut, status_code=201)
def create_event_process_step(step_in: schemas.EventProcessStepCreate, db: Session = Depends(get_db)):
    return crud.create_event_process_step(db, step_in)


@app.put("/api/event-process-steps/{step_id}", response_model=schemas.EventProcessStepDetailOut)
def update_event_process_step(step_id: int, step_in: schemas.EventProcessStepUpdate, db: Session = Depends(get_db)):
    step = db.query(models.EventProcessStep).filter(models.EventProcessStep.id == step_id).first()
    if step is None:
        return JSONResponse(status_code=404, content={"error": "Event process step not found"})
    return crud.update_event_process_step(db, step, step_in)


@app.delete("/api/event-process-steps/{step_id}", status_code=204)
def delete_event_process_step(step_id: int, db: Session = Depends(get_db)):
    step = db.query(models.EventProcessStep).filter(models.EventProcessStep.id == step_id).first()
    if step is None:
        return JSONResponse(status_code=404, content={"error": "Event process step not found"})
    crud.delete_event_process_step(db, step)
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------


@app.get("/api/stats", response_model=schemas.StatsResponse)
def get_stats(db: Session = Depends(get_db)):
    return crud.get_stats(db)


@app.put("/api/stats", response_model=schemas.StatsResponse)
def update_stats(stats_in: schemas.StatsUpdate, db: Session = Depends(get_db)):
    result = crud.update_stats(db, stats_in)
    enqueue_and_broadcast(db, "stats.updated", {"source": "tours"})
    return result


# ---------------------------------------------------------------------------
# Inquiries
# ---------------------------------------------------------------------------


@app.post(
    "/api/inquiries",
    response_model=schemas.InquiryResponse,
    status_code=201,
    responses={400: {"model": schemas.ValidationErrorResponse}, 429: {"model": schemas.ErrorResponse}},
    dependencies=[Depends(rate_limit_inquiries)],
)
def create_inquiry(
    inquiry_in: schemas.InquiryCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    inquiry = crud.create_inquiry(db, inquiry_in)

    # Notify we_travel_service (webhook) and this service's own admin UI (local SSE
    # broadcast). we_travel_service's handler is a no-op on the data side — the CRM
    # upsert below already writes directly into we_travel.contacts since all three
    # services share this Postgres instance — it exists purely to drive the live
    # update in the WeTravel admin's contacts list.
    name_parts_for_event = inquiry_in.name.strip().split(None, 1)
    enqueue_and_broadcast(db, "contact.created", {
        "first_name": name_parts_for_event[0] if name_parts_for_event else "Inquirer",
        "last_name": name_parts_for_event[1] if len(name_parts_for_event) > 1 else "",
        "email": inquiry_in.email, "source": "Tours Portal Inquiry",
    }, targets={"we_travel"})

    # ── CRM Contact Integration ──
    # cf261126 contact-data (B5): one call resolves/creates both the CRM lead
    # (we_travel.contacts) and the marketing contact (brevo.contacts), exactly
    # like trip-service. The old raw SQL replaced the whole attributes JSON,
    # wrote phone "-" and marked every inquirer "subscribed" without consent.
    try:
        from sqlalchemy import text
        import json
        from backend.brevo_services.app.identity import (
            append_to_text_field, inquiry_contact_data, resolve_or_create_contact,
            save_form_data, set_attribute_if_missing,
        )

        name_parts = inquiry_in.name.strip().split(None, 1)
        first_name = name_parts[0] if name_parts else None
        last_name = name_parts[1] if len(name_parts) > 1 else None
        form_val = inquiry_in.formType.value if hasattr(inquiry_in.formType, "value") else inquiry_in.formType

        lang_val = (inquiry_in.language or "").strip() or None
        if lang_val in ("ES", "ESP", "Spanish"):
            lang_val = "Spanish"
        elif lang_val in ("FR", "FRA", "French"):
            lang_val = "French"
        elif lang_val in ("PT", "PORT", "Portuguese"):
            lang_val = "Portuguese"
        elif lang_val in ("EN", "ENG", "English"):
            lang_val = "English"

        subscribed = bool(inquiry_in.subscribeNewsletter)
        resolved = resolve_or_create_contact(
            db,
            inquiry_in.email,
            first_name=first_name,
            last_name=last_name,
            phone=(inquiry_in.phone or "").strip() or None,
            language=lang_val,
            country=(inquiry_in.country or "").strip() or None,
            source=f"Tours Portal ({form_val})",
            # GDPR: subscribed / marketing_opt_in only when the newsletter box
            # was ticked; otherwise a new contact stays opted out and an
            # existing contact's consent is left untouched.
            marketing_opt_in=subscribed,
            consent_source="Tours Contact Form" if subscribed else None,
        )
        contact = resolved.contact
        save_form_data(db, contact, inquiry_contact_data(
            inquiry_type=form_val,
            message=inquiry_in.message,
            city=inquiry_in.city,
            group_size=inquiry_in.groupSize,
            interests=inquiry_in.interests,
            preferred_date=inquiry_in.date,
            package_type=inquiry_in.packageType,
            duration=inquiry_in.duration,
        ), source="Tours Portal Inquiry", context="Tours Portal Inquiry")
        if inquiry_in.fields:
            save_form_data(db, contact, {
                str(k)[:64]: v for k, v in list(inquiry_in.fields.items())[:40] if not isinstance(v, dict)
            }, source="Tours Contact Form", context="Tours Portal Inquiry")
        append_to_text_field(contact, "favorite_destinations", inquiry_in.city)
        set_attribute_if_missing(contact, "tipo_de_cliente", "Tours")
        if subscribed:
            set_attribute_if_missing(contact, "bd_newsletter", "General Updates")
        db.flush()
        contact_id_to_member = contact.id

        # ── Auto-Subscribe to Lists mapping inquiry types ──
        inquiry_type_str = "Tour Package Inquiry"
        if form_val == "workshop":
            inquiry_type_str = "Architecture Workshops"
        elif form_val == "talk":
            inquiry_type_str = "Architecture Talks"
        elif form_val == "tailor-made":
            inquiry_type_str = "Tailor-made Tours"
        elif form_val == "newsletter" or form_val == "Newsletter Subscription":
            inquiry_type_str = "Newsletter Subscription"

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
    except Exception as crm_err:
        db.rollback()
        print("CRM Lead Integration Error (Tours Portal):", crm_err)

    # Dispatch confirmation email in the background asynchronously
    background_tasks.add_task(
        send_inquiry_confirmation_email,
        inquiry_in.model_dump()
    )
    
    return crud.inquiry_to_out(inquiry)


def _require_staff_login(request: Request) -> None:
    """Inquiries hold visitors' personal data: reading them needs an Admin
    Portal (staff) login, like every write (see _staff_only_writes)."""
    from backend.we_travel_service.app.middleware.auth import staff_user_from_authorization

    if staff_user_from_authorization(request.headers.get("authorization")) is None:
        raise HTTPException(status_code=401, detail="Admin Portal login required")


def _inquiry_extras(raw: str | None) -> dict:
    """Phone, country, newsletter choice and admin-added form answers kept in
    tours.inquiries.extra_fields (JSON)."""
    import json

    try:
        extra = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        extra = {}
    if not isinstance(extra, dict):
        extra = {}
    fields = extra.get("fields")
    return {
        "phone": extra.get("phone"),
        "country": extra.get("country"),
        "subscribeNewsletter": bool(extra.get("subscribeNewsletter", False)),
        "formFields": fields if isinstance(fields, dict) and fields else None,
    }


@app.get("/api/inquiries", response_model=schemas.InquiriesResponse, dependencies=[Depends(_require_staff_login)])
def list_inquiries(
    status: str | None = None, lang: str | None = None, contact_id: str | None = None, db: Session = Depends(get_db)
):
    # `lang` is accepted but ignored: the list shows the visitor's own words
    # (no machine translation), the same as trips inquiries.
    query = db.query(models.Inquiry)
    if status:
        query = query.filter(models.Inquiry.status == status)
    if contact_id:
        query = query.filter(models.Inquiry.brevo_contact_id == contact_id)
    inquiries = query.order_by(models.Inquiry.created_at.desc()).all()

    data_list = []
    for i in inquiries:
        item = {
            "id": str(i.id),
            "formType": i.form_type,
            "status": i.status,
            "name": i.name,
            "email": i.email,
            "city": i.city,
            "date": i.date.isoformat() if i.date else None,
            "packageType": i.package_type,
            "groupSize": i.group_size,
            "duration": i.duration,
            "interests": i.interests,
            "message": i.message,
            "source": i.source,
            "language": i.language,
            "createdAt": i.created_at,
            "brevoContactId": i.brevo_contact_id,
            **_inquiry_extras(i.extra_fields),
        }
        # Form fields 01/12: the columns win; extra_fields only for older rows.
        if i.phone:
            item["phone"] = i.phone
        if i.country:
            item["country"] = i.country
        if i.subscribe_newsletter is not None:
            item["subscribeNewsletter"] = bool(i.subscribe_newsletter)
        item["privacyConsent"] = i.privacy_consent
        item["privacyConsentAt"] = i.privacy_consent_at
        data_list.append(item)
    return {"data": data_list}


@app.put("/api/inquiries/{inquiry_id}", response_model=schemas.InquiryResponse)
def update_inquiry(inquiry_id: str, status: str, db: Session = Depends(get_db)):
    try:
        inquiry_int_id = int(inquiry_id)
    except ValueError:
        return JSONResponse(status_code=400, content={"error": "Invalid inquiry ID"})

    inquiry = db.query(models.Inquiry).filter(models.Inquiry.id == inquiry_int_id).first()
    if inquiry is None:
        return JSONResponse(status_code=404, content={"error": "Inquiry not found"})
    inquiry.status = status
    db.commit()
    db.refresh(inquiry)
    return crud.inquiry_to_out(inquiry)


@app.delete("/api/inquiries/{inquiry_id}", status_code=204)
def delete_inquiry(inquiry_id: str, db: Session = Depends(get_db)):
    try:
        inquiry_int_id = int(inquiry_id)
    except ValueError:
        return JSONResponse(status_code=400, content={"error": "Invalid inquiry ID"})

    inquiry = db.query(models.Inquiry).filter(models.Inquiry.id == inquiry_int_id).first()
    if inquiry is None:
        return JSONResponse(status_code=404, content={"error": "Inquiry not found"})
    db.delete(inquiry)
    db.commit()
    return Response(status_code=204)


# Page Galleries API
@app.get("/api/page-galleries", response_model=schemas.PageGalleryListResponse)
def list_page_galleries(db: Session = Depends(get_db)):
    items = db.query(models.PageGallery).all()
    return {"data": items}


@app.get("/api/page-galleries/{page_slug}", response_model=schemas.PageGalleryOut)
def get_page_gallery(page_slug: str, db: Session = Depends(get_db)):
    return crud.get_or_create_page_gallery(db, page_slug)


@app.put("/api/page-galleries/{page_slug}", response_model=schemas.PageGalleryOut)
def update_page_gallery(page_slug: str, data_in: schemas.PageGalleryUpdate, db: Session = Depends(get_db)):
    gallery = crud.get_or_create_page_gallery(db, page_slug)
    image_urls = data_in.image_urls if data_in.image_urls is not None else ""
    return crud.update_page_gallery(db, gallery, image_urls)


def sanitize_url(url: str | None, request: Request) -> str | None:
    if not url:
        return url
    if "/uploads/" in url:
        parts = url.split("/uploads/")
        filename = parts[-1]
        host = request.headers.get("host", "localhost:8000")
        proto = request.headers.get("x-forwarded-proto", "http")
        return f"{proto}://{host}/uploads/{filename}"
    return url


def sanitize_cms_page_urls(page_dict: dict, request: Request) -> dict:
    for sec in page_dict.get("sections", []):
        if "image_url" in sec:
            sec["image_url"] = sanitize_url(sec["image_url"], request)
        for item in sec.get("items", []):
            if "image_url" in item:
                item["image_url"] = sanitize_url(item["image_url"], request)
            if "link_url" in item:
                item["link_url"] = sanitize_url(item["link_url"], request)
    return page_dict


# CMS Pages API (generic page/section content, e.g. homepage hero)
@app.get("/api/cms/pages", response_model=schemas.CmsPageListResponse)
def list_cms_pages(db: Session = Depends(get_db)):
    return {"data": crud.list_cms_pages(db)}


@app.get("/api/cms/pages/{page_slug}", response_model=schemas.CmsPageOut)
def get_cms_page(page_slug: str, request: Request, lang: str | None = None, db: Session = Depends(get_db)):
    page = crud.get_or_create_cms_page(db, page_slug)
    lang_code = normalize_lang_code(lang)
    page_dict = crud.get_translated_page_dict(db, page, lang_code)
    return sanitize_cms_page_urls(page_dict, request)


@app.put("/api/cms/pages/{page_slug}/sections/{section_key}", response_model=schemas.CmsSectionOut)
def upsert_cms_section(page_slug: str, section_key: str, data_in: schemas.CmsSectionUpsert, request: Request, lang: str | None = None, translate: bool = True, db: Session = Depends(get_db)):
    # translate=false: store this language only — no machine translation is
    # generated for the other languages (used to import each language domain's
    # original text, client feedback 23/11 §3.1).
    page = crud.get_or_create_cms_page(db, page_slug)
    lang_code = normalize_lang_code(lang)
    sec = crud.upsert_cms_section(db, page, section_key, data_in.model_dump(exclude_none=True), lang_code, translate=translate)
    trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language=lang_code).first()
    res = {
        "id": sec.id,
        "section_key": sec.section_key,
        "title": trans.title if trans else sec.title,
        "subtitle": trans.subtitle if trans else sec.subtitle,
        "body": trans.body if trans else sec.body,
        "image_url": trans.image_url if (trans and trans.image_url is not None) else sec.image_url,
        "media_json": getattr(sec, "media_json", None),
        "sort_order": sec.sort_order if sec.sort_order is not None else 0,
        "items": []
    }
    res["image_url"] = sanitize_url(res["image_url"], request)
    return res


# CMS Section Items API (repeatable rows within a section — marquee
# phrases, tiles, links, discount tiers, etc.)
@app.post("/api/cms/pages/{page_slug}/sections/{section_key}/items", response_model=schemas.CmsSectionItemOut, status_code=201)
def create_cms_section_item(page_slug: str, section_key: str, data_in: schemas.CmsSectionItemUpsert, request: Request, lang: str | None = None, db: Session = Depends(get_db)):
    page = crud.get_or_create_cms_page(db, page_slug)
    section = crud.get_or_create_cms_section(db, page, section_key)
    lang_code = normalize_lang_code(lang)
    item = crud.create_cms_section_item(db, section, data_in.model_dump(exclude_none=True), lang_code)
    trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language=lang_code).first()
    res = {
        "id": item.id,
        "title": trans.title if trans else item.title,
        "subtitle": trans.subtitle if trans else item.subtitle,
        "body": trans.body if trans else item.body,
        "image_url": trans.image_url if (trans and trans.image_url is not None) else item.image_url,
        "link_url": trans.link_url if (trans and trans.link_url is not None) else item.link_url,
        "sort_order": item.sort_order
    }
    res["image_url"] = sanitize_url(res["image_url"], request)
    res["link_url"] = sanitize_url(res["link_url"], request)
    return res


@app.put("/api/cms/pages/{page_slug}/sections/{section_key}/items/{item_id}", response_model=schemas.CmsSectionItemOut)
def update_cms_section_item(page_slug: str, section_key: str, item_id: int, data_in: schemas.CmsSectionItemUpsert, request: Request, lang: str | None = None, db: Session = Depends(get_db)):
    item = crud.get_cms_section_item(db, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    lang_code = normalize_lang_code(lang)
    updated_item = crud.update_cms_section_item(db, item, data_in.model_dump(exclude_none=True), lang_code)
    trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=updated_item.id, language=lang_code).first()
    res = {
        "id": updated_item.id,
        "title": trans.title if trans else updated_item.title,
        "subtitle": trans.subtitle if trans else updated_item.subtitle,
        "body": trans.body if trans else updated_item.body,
        "image_url": trans.image_url if (trans and trans.image_url is not None) else updated_item.image_url,
        "link_url": trans.link_url if (trans and trans.link_url is not None) else updated_item.link_url,
        "sort_order": updated_item.sort_order
    }
    res["image_url"] = sanitize_url(res["image_url"], request)
    res["link_url"] = sanitize_url(res["link_url"], request)
    return res


@app.delete("/api/cms/pages/{page_slug}/sections/{section_key}/items/{item_id}", status_code=204)
def delete_cms_section_item(page_slug: str, section_key: str, item_id: int, db: Session = Depends(get_db)):
    item = crud.get_cms_section_item(db, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    crud.delete_cms_section_item(db, item)


# CMS Forms API (dynamic form builder - admin can add/edit/delete/reorder
# fields on the Tours site's contact-style forms without a code change)
@app.get("/api/cms/forms", response_model=schemas.CmsFormListResponse)
def list_cms_forms(lang: str = "ENG", db: Session = Depends(get_db)):
    lang_code = normalize_lang_code(lang)
    return {"data": crud.list_decoupled_forms(db, lang_code)}


@app.get("/api/cms/forms/{form_key}", response_model=schemas.CmsFormOut)
def get_cms_form(form_key: str, lang: str = "ENG", db: Session = Depends(get_db)):
    lang_code = normalize_lang_code(lang)
    form = crud.get_decoupled_form(db, form_key, lang_code)
    if not form:
        raise HTTPException(status_code=404, detail="Form not found")
    return form


@app.put("/api/cms/forms/{form_key}", response_model=schemas.CmsFormOut)
def update_cms_form(form_key: str, data_in: schemas.CmsFormUpsert, lang: str = "ENG", db: Session = Depends(get_db)):
    lang_code = normalize_lang_code(lang)
    form = crud.update_decoupled_form(db, form_key, data_in.model_dump(exclude_none=True), lang_code)
    if not form:
        raise HTTPException(status_code=404, detail="Form not found")
    return form


@app.post("/api/cms/forms/{form_key}/fields", response_model=schemas.CmsFormFieldOut, status_code=201)
def create_cms_form_field(form_key: str, data_in: schemas.CmsFormFieldUpsert, lang: str = "ENG", db: Session = Depends(get_db)):
    if not data_in.name or not data_in.label:
        raise HTTPException(status_code=422, detail="name and label are required")
    lang_code = normalize_lang_code(lang)
    field = crud.create_decoupled_field(db, form_key, data_in.model_dump(exclude_none=True), lang_code)
    if not field:
        raise HTTPException(status_code=400, detail="Failed to create field")
    return field


@app.put("/api/cms/forms/{form_key}/fields/{field_id}", response_model=schemas.CmsFormFieldOut)
def update_cms_form_field(form_key: str, field_id: int, data_in: schemas.CmsFormFieldUpsert, lang: str = "ENG", db: Session = Depends(get_db)):
    lang_code = normalize_lang_code(lang)
    field = crud.update_decoupled_field(db, form_key, field_id, data_in.model_dump(exclude_none=True), lang_code)
    if not field:
        raise HTTPException(status_code=404, detail="Field not found")
    return field


@app.delete("/api/cms/forms/{form_key}/fields/{field_id}", status_code=204)
def delete_cms_form_field(form_key: str, field_id: int, db: Session = Depends(get_db)):
    success = crud.delete_decoupled_field(db, form_key, field_id)
    if not success:
        raise HTTPException(status_code=404, detail="Field not found")


# ---------------------------------------------------------------------------
# Image uploads (Cloudinary)
# ---------------------------------------------------------------------------


def _checked_image_upload(filename: str, content_type: Optional[str], content: bytes, is_video: bool):
    """QA 12/12 #2: the same rules as the Admin's other uploader
    (we_travel /upload): images only (or a video), size limits from the server
    settings, iPhone HEIC converted to JPEG, big photos downscaled. Refusals are
    HTTP errors with a sentence the Admin shows as is — before, any file was
    stored and every failure was a bare "Image upload failed".
    Returns (content, filename)."""
    import os as _os
    from backend.we_travel_service.app.config import settings as wt_settings
    from backend.we_travel_service.app.routers.v1 import uploads as wt_uploads

    ext = _os.path.splitext(filename or "")[1].lower()
    ct = (content_type or "").lower()
    size_mb = len(content) / (1024 * 1024)
    if not content:
        raise HTTPException(status_code=400, detail="The file is empty. Choose the image again.")
    if is_video:
        max_mb = wt_settings.MAX_UPLOAD_SIZE_MB
        if size_mb > max_mb:
            raise HTTPException(status_code=413, detail=f"File too large ({size_mb:.1f} MB). Videos can be at most {max_mb} MB.")
        return content, filename
    if ext in wt_uploads.HEIC_EXTENSIONS or ct in wt_uploads.HEIC_TYPES:
        if not wt_uploads._heic_supported():
            raise HTTPException(
                status_code=415,
                detail="Unsupported format: HEIC/HEIF (iPhone) photos can't be shown on websites. "
                       "Export the photo as JPEG or PNG and upload it again.",
            )
        converted = wt_uploads._heic_to_jpeg(content)
        if converted is None:
            raise HTTPException(status_code=415, detail="This HEIC photo could not be converted. Export it as JPEG and upload it again.")
        content, ext = converted, ".jpg"
        filename = _os.path.splitext(filename or "photo")[0] + ".jpg"
    elif ext not in wt_uploads.IMAGE_EXTENSIONS:
        shown = ext or ct or "unknown"
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported format ({shown}). Upload a JPG, PNG, WebP, GIF, AVIF or SVG image.",
        )
    max_mb = min(wt_settings.MAX_IMAGE_UPLOAD_MB, wt_settings.MAX_UPLOAD_SIZE_MB)
    if len(content) > max_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"File too large ({size_mb:.1f} MB). Images can be at most {max_mb} MB.")
    if ext in wt_uploads.OPTIMIZABLE_EXTENSIONS:
        content = wt_uploads.optimize_image(content, ext)
    return content, filename


@app.post("/api/uploads/image", response_model=schemas.ImageUploadResponse)
async def upload_image(request: Request, file: UploadFile = File(...)):
    content = await file.read()
    filename = file.filename or "upload"
    # Client feedback 04/12: CMS videos (hero videos, cover videos) are stored
    # in a format every browser plays — see video_web.py. Runs off the event loop.
    from . import video_web
    is_video = video_web.is_video_name(filename, file.content_type)
    content, filename = _checked_image_upload(filename, file.content_type, content, is_video)
    if is_video:
        from starlette.concurrency import run_in_threadpool
        stored = await run_in_threadpool(video_web.store_video, "uploads", content, filename)
        return {"url": crud.upload_url(request, stored.filename), "processing": stored.processing}
    url = crud.upload_image(request, content, filename)
    return {"url": url}

