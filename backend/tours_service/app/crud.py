import io

import cloudinary
import cloudinary.uploader
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from . import models, schemas
from .config import settings

cloudinary.config(
    cloud_name=settings.cloudinary_cloud_name,
    api_key=settings.cloudinary_api_key,
    api_secret=settings.cloudinary_api_secret,
    secure=True,
)


def _paginate(query, limit: int | None, page: int | None):
    total = query.count()
    if page is not None:
        page = max(page, 1)
        limit = limit or 20
        query = query.offset((page - 1) * limit).limit(limit)
    elif limit is not None:
        query = query.limit(limit)
    return query.all(), total, page, limit


# ---------------------------------------------------------------------------
# Destinations
# ---------------------------------------------------------------------------


def list_destinations(
    db: Session,
    q: str | None = None,
    country: str | None = None,
    region: str | None = None,
    slugs: list[str] | None = None,
    exclude: str | None = None,
    limit: int | None = None,
    page: int | None = None,
):
    query = (
        db.query(models.Destination)
        .join(models.Country, models.Destination.country_id == models.Country.id)
        .join(models.Continent, models.Country.continent_id == models.Continent.id)
    )
    if q:
        query = query.filter(models.Destination.name.ilike(f"%{q}%"))
    if country:
        query = query.filter(func.lower(models.Country.name) == country.lower())
    if region:
        query = query.filter(func.lower(models.Continent.name) == region.lower())
    if slugs:
        query = query.filter(models.Destination.slug.in_(slugs))
    if exclude:
        query = query.filter(models.Destination.slug != exclude)

    query = query.order_by(models.Destination.name)
    return _paginate(query, limit, page)


def get_destination_by_slug(db: Session, slug: str) -> models.Destination | None:
    return (
        db.query(models.Destination)
        .join(models.Country, models.Destination.country_id == models.Country.id)
        .join(models.Continent, models.Country.continent_id == models.Continent.id)
        .filter(models.Destination.slug == slug)
        .first()
    )


def destination_to_out(destination: models.Destination) -> dict:
    return {
        "slug": destination.slug,
        "name": destination.name,
        "country": destination.country.name,
        "continent": destination.country.continent.name,
        "image": destination.image_url,
        "description": destination.description,
        "sourceUrl": destination.source_url,
    }


def list_regions_with_counts(db: Session) -> list[dict]:
    rows = (
        db.query(models.Continent.name, func.count(models.Destination.id))
        .join(models.Country, models.Country.continent_id == models.Continent.id)
        .join(models.Destination, models.Destination.country_id == models.Country.id)
        .group_by(models.Continent.name)
        .order_by(models.Continent.name)
        .all()
    )
    return [{"region": name, "count": count} for name, count in rows]


# ---------------------------------------------------------------------------
# Tours
# ---------------------------------------------------------------------------


def _tour_query(db: Session):
    return db.query(models.Tour).options(
        selectinload(models.Tour.description_paragraphs),
        selectinload(models.Tour.gallery),
        selectinload(models.Tour.meta),
        selectinload(models.Tour.related_from).selectinload(models.TourRelation.related_tour),
    )


def list_tours(
    db: Session,
    slugs: list[str] | None = None,
    city: str | None = None,
    limit: int | None = None,
    page: int | None = None,
):
    query = _tour_query(db)
    if slugs:
        query = query.filter(models.Tour.slug.in_(slugs))
    if city:
        query = query.filter(func.lower(models.Tour.city) == city.lower())
    query = query.order_by(models.Tour.title)
    return _paginate(query, limit, page)


def get_tour_by_slug(db: Session, slug: str) -> models.Tour | None:
    return _tour_query(db).filter(models.Tour.slug == slug).first()


def tour_to_list_item(tour: models.Tour) -> dict:
    return {
        "slug": tour.slug,
        "title": tour.title,
        "city": tour.city,
        "heroImage": tour.hero_image_url,
        "gallery": [image.image_url for image in tour.gallery],
        "meta": [{"label": m.label, "value": m.value} for m in tour.meta],
        "relatedSlugs": [rel.related_tour.slug for rel in tour.related_from],
    }


def tour_to_detail(tour: models.Tour) -> dict:
    return {
        **tour_to_list_item(tour),
        "description": [paragraph.body for paragraph in tour.description_paragraphs],
        "sourceUrl": tour.source_url,
    }


# ---------------------------------------------------------------------------
# Tour packages
# ---------------------------------------------------------------------------


def list_tour_packages(db: Session) -> list[models.TourPackage]:
    return db.query(models.TourPackage).order_by(models.TourPackage.sort_order).all()


def tour_package_to_out(package: models.TourPackage) -> dict:
    return {"duration": package.duration_code, "title": package.title, "body": package.body}


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------


def list_reviews(db: Session, context: str | None = None, limit: int | None = None):
    query = db.query(models.Review)
    if context:
        normalized = context.strip().lower().replace(" ", "-")
        query = query.filter(func.lower(func.replace(models.Review.context_type, " ", "-")) == normalized)
    query = query.order_by(models.Review.created_at.desc())
    total = query.count()
    if limit is not None:
        query = query.limit(limit)
    return query.all(), total


def review_to_out(review: models.Review) -> dict:
    context = review.context_type
    if review.context_location:
        context = f"{context} · {review.context_location}"
    return {
        "id": str(review.id),
        "context": context,
        "authorName": review.author_name,
        "body": review.body,
        "createdAt": review.created_at,
    }


# ---------------------------------------------------------------------------
# Testimonials
# ---------------------------------------------------------------------------


def list_testimonials(db: Session, tag: str | None = None, limit: int | None = None):
    query = db.query(models.Testimonial)
    if tag:
        query = query.filter(models.Testimonial.tag == tag)
    query = query.order_by(models.Testimonial.sort_order)
    if limit is not None:
        query = query.limit(limit)
    return query.all()


def testimonial_to_out(testimonial: models.Testimonial) -> dict:
    return {
        "id": str(testimonial.id),
        "tag": testimonial.tag,
        "quote": testimonial.quote,
        "authorName": testimonial.author_name,
    }


# ---------------------------------------------------------------------------
# Blog posts
# ---------------------------------------------------------------------------


def list_blog_posts(db: Session, tag: str | None = None, limit: int | None = None):
    query = db.query(models.BlogPost)
    if tag:
        query = query.filter(models.BlogPost.tag == tag)
    query = query.order_by(models.BlogPost.published_at.desc())
    total = query.count()
    if limit is not None:
        query = query.limit(limit)
    return query.all(), total


def blog_post_to_out(post: models.BlogPost) -> dict:
    return {
        "id": str(post.id),
        "title": post.title,
        "image": post.image_url,
        "tag": post.tag,
        "url": post.url,
        "publishedAt": post.published_at,
    }


# ---------------------------------------------------------------------------
# News
# ---------------------------------------------------------------------------


def list_news(db: Session, limit: int | None = None):
    query = db.query(models.NewsArticle).order_by(models.NewsArticle.published_at.desc())
    if limit is not None:
        query = query.limit(limit)
    return query.all()


def news_article_to_out(article: models.NewsArticle) -> dict:
    return {
        "id": str(article.id),
        "image": article.image_url,
        "title": article.title,
        "body": article.body,
        "url": article.url,
        "publishedAt": article.published_at,
    }


# ---------------------------------------------------------------------------
# Events info
# ---------------------------------------------------------------------------


def get_events_info(db: Session) -> dict:
    categories = db.query(models.EventCategory).order_by(models.EventCategory.sort_order).all()
    offers = db.query(models.EventOffer).order_by(models.EventOffer.sort_order).all()
    steps = db.query(models.EventProcessStep).order_by(models.EventProcessStep.sort_order).all()
    return {
        "categories": [{"title": c.title, "body": c.body} for c in categories],
        "offer": [{"title": o.title, "body": o.body} for o in offers],
        "process": [{"step": s.step_number, "title": s.title, "body": s.body} for s in steps],
    }


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

_STATS_LABEL_KEY_MAP = {
    "collaborators": "collaborators",
    "cities": "cities",
    "countries": "countries",
    "personsperyear": "personsPerYear",
    "clients": "clients",
}


def get_stats(db: Session) -> dict:
    rows = db.query(models.CompanyStat).all()
    result = {"collaborators": 0, "cities": 0, "countries": 0, "personsPerYear": 0, "clients": 0}
    for row in rows:
        key = _STATS_LABEL_KEY_MAP.get(row.label.strip().lower().replace(" ", ""))
        if key:
            result[key] = int(row.value.replace(",", ""))
    return result


# ---------------------------------------------------------------------------
# Inquiries
# ---------------------------------------------------------------------------


def create_inquiry(db: Session, inquiry_in: schemas.InquiryCreate) -> models.Inquiry:
    inquiry = models.Inquiry(
        form_type=inquiry_in.formType,
        name=inquiry_in.name,
        email=inquiry_in.email,
        city=inquiry_in.city,
        date=inquiry_in.date,
        package_type=inquiry_in.packageType,
        group_size=inquiry_in.groupSize,
        duration=inquiry_in.duration,
        interests=inquiry_in.interests,
        message=inquiry_in.message,
        source=inquiry_in.source,
        status="received",
    )
    db.add(inquiry)
    db.commit()
    db.refresh(inquiry)
    return inquiry


def inquiry_to_out(inquiry: models.Inquiry) -> dict:
    return {"id": str(inquiry.id), "status": inquiry.status, "createdAt": inquiry.created_at}


# ---------------------------------------------------------------------------
# Image uploads (Cloudinary)
# ---------------------------------------------------------------------------


def upload_image(file_bytes: bytes, filename: str) -> str:
    result = cloudinary.uploader.upload(io.BytesIO(file_bytes), folder="architectural-canvas", filename=filename)
    return result["secure_url"]
