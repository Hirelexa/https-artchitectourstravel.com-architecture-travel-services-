import time
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from . import crud, schemas
from .config import settings
from .db_config import Base, engine, get_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Artchitectours API", version="1.0.0", lifespan=lifespan)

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
# Tours
# ---------------------------------------------------------------------------


@app.get("/api/tours", response_model=schemas.TourListResponse)
def list_tours(
    slugs: str | None = None,
    city: str | None = None,
    limit: int | None = None,
    page: int | None = None,
    db: Session = Depends(get_db),
):
    items, total, page, limit = crud.list_tours(
        db, slugs=_split_csv(slugs), city=city, limit=limit, page=page
    )
    return {
        "data": [crud.tour_to_list_item(item) for item in items],
        "meta": {"total": total, "page": page, "limit": limit},
    }


@app.get(
    "/api/tours/{slug}",
    response_model=schemas.TourDetail,
    responses={404: {"model": schemas.ErrorResponse}},
)
def get_tour(slug: str, db: Session = Depends(get_db)):
    tour = crud.get_tour_by_slug(db, slug)
    if tour is None:
        return JSONResponse(status_code=404, content={"error": "Tour not found"})
    return crud.tour_to_detail(tour)


# ---------------------------------------------------------------------------
# Tour packages
# ---------------------------------------------------------------------------


@app.get("/api/tour-packages", response_model=schemas.TourPackagesResponse)
def list_tour_packages(db: Session = Depends(get_db)):
    packages = crud.list_tour_packages(db)
    return {"data": [crud.tour_package_to_out(p) for p in packages]}


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------


@app.get("/api/reviews", response_model=schemas.ReviewsResponse)
def list_reviews(context: str | None = None, limit: int | None = None, db: Session = Depends(get_db)):
    items, total = crud.list_reviews(db, context=context, limit=limit)
    return {"data": [crud.review_to_out(item) for item in items], "meta": {"total": total}}


# ---------------------------------------------------------------------------
# Testimonials
# ---------------------------------------------------------------------------


@app.get("/api/testimonials", response_model=schemas.TestimonialsResponse)
def list_testimonials(tag: str | None = None, limit: int | None = None, db: Session = Depends(get_db)):
    items = crud.list_testimonials(db, tag=tag, limit=limit)
    return {"data": [crud.testimonial_to_out(item) for item in items]}


# ---------------------------------------------------------------------------
# Blog posts
# ---------------------------------------------------------------------------


@app.get("/api/blog-posts", response_model=schemas.BlogPostsResponse)
def list_blog_posts(limit: int | None = None, tag: str | None = None, db: Session = Depends(get_db)):
    items, total = crud.list_blog_posts(db, tag=tag, limit=limit)
    return {"data": [crud.blog_post_to_out(item) for item in items], "meta": {"total": total}}


# ---------------------------------------------------------------------------
# News
# ---------------------------------------------------------------------------


@app.get("/api/news", response_model=schemas.NewsResponse)
def list_news(limit: int | None = None, db: Session = Depends(get_db)):
    items = crud.list_news(db, limit=limit)
    return {"data": [crud.news_article_to_out(item) for item in items]}


# ---------------------------------------------------------------------------
# Events info
# ---------------------------------------------------------------------------


@app.get("/api/events-info", response_model=schemas.EventsInfoResponse)
def get_events_info(db: Session = Depends(get_db)):
    return crud.get_events_info(db)


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------


@app.get("/api/stats", response_model=schemas.StatsResponse)
def get_stats(db: Session = Depends(get_db)):
    return crud.get_stats(db)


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
def create_inquiry(inquiry_in: schemas.InquiryCreate, db: Session = Depends(get_db)):
    inquiry = crud.create_inquiry(db, inquiry_in)
    return crud.inquiry_to_out(inquiry)


# ---------------------------------------------------------------------------
# Image uploads (Cloudinary)
# ---------------------------------------------------------------------------


@app.post("/api/uploads/image", response_model=schemas.ImageUploadResponse)
async def upload_image(file: UploadFile = File(...)):
    content = await file.read()
    url = crud.upload_image(content, file.filename or "upload")
    return {"url": url}
