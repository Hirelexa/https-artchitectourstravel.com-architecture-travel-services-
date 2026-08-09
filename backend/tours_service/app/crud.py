import io
import datetime

import cloudinary
import cloudinary.uploader
from sqlalchemy import func
from sqlalchemy.orm import Session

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
# Tour packages
# ---------------------------------------------------------------------------


def list_tour_packages(db: Session) -> list[models.TourPackage]:
    return db.query(models.TourPackage).order_by(models.TourPackage.sort_order).all()


def tour_package_to_out(package: models.TourPackage) -> dict:
    return {"id": package.id, "duration": package.duration_code, "title": package.title, "body": package.body}


def create_tour_package(db: Session, package_in: schemas.TourPackageCreate) -> models.TourPackage:
    max_order = db.query(func.max(models.TourPackage.sort_order)).scalar() or 0
    package = models.TourPackage(
        duration_code=package_in.duration,
        title=package_in.title,
        body=package_in.body,
        sort_order=max_order + 1,
    )
    db.add(package)
    db.commit()
    db.refresh(package)
    return package


def update_tour_package(db: Session, package: models.TourPackage, package_in: schemas.TourPackageUpdate) -> models.TourPackage:
    data = package_in.model_dump(exclude_unset=True)
    if "duration" in data:
        package.duration_code = data["duration"]
    if "title" in data:
        package.title = data["title"]
    if "body" in data:
        package.body = data["body"]
    db.commit()
    db.refresh(package)
    return package


def delete_tour_package(db: Session, package: models.TourPackage) -> None:
    db.delete(package)
    db.commit()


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


def create_review(db: Session, review_in: schemas.ReviewCreate) -> models.Review:
    db_obj = models.Review(
        context_type=review_in.context,
        author_name=review_in.authorName,
        body=review_in.body,
        created_at=datetime.datetime.now(datetime.timezone.utc)
    )
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def update_review(db: Session, review: models.Review, review_in: schemas.ReviewUpdate) -> models.Review:
    if review_in.context is not None:
        review.context_type = review_in.context
    if review_in.authorName is not None:
        review.author_name = review_in.authorName
    if review_in.body is not None:
        review.body = review_in.body
    db.commit()
    db.refresh(review)
    return review


def delete_review(db: Session, review: models.Review):
    db.delete(review)
    db.commit()


# ---------------------------------------------------------------------------
# Testimonials
# ---------------------------------------------------------------------------


def list_testimonials(db: Session, tag: str | None = None, limit: int | None = None, lang: str = "ENG"):
    query = db.query(models.Testimonial).filter(models.Testimonial.language == lang)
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
        "language": testimonial.language,
    }


def create_testimonial(db: Session, testimonial_in: schemas.TestimonialCreate) -> models.Testimonial:
    max_order = db.query(func.max(models.Testimonial.sort_order)).scalar() or 0
    testimonial = models.Testimonial(
        tag=testimonial_in.tag,
        quote=testimonial_in.quote,
        author_name=testimonial_in.authorName,
        language=testimonial_in.language,
        sort_order=max_order + 1,
    )
    db.add(testimonial)
    db.commit()
    db.refresh(testimonial)
    return testimonial


def update_testimonial(db: Session, testimonial: models.Testimonial, testimonial_in: schemas.TestimonialUpdate) -> models.Testimonial:
    data = testimonial_in.model_dump(exclude_unset=True)
    if "tag" in data:
        testimonial.tag = data["tag"]
    if "quote" in data:
        testimonial.quote = data["quote"]
    if "authorName" in data:
        testimonial.author_name = data["authorName"]
    if "language" in data:
        testimonial.language = data["language"]
    db.commit()
    db.refresh(testimonial)
    return testimonial


def delete_testimonial(db: Session, testimonial: models.Testimonial) -> None:
    db.delete(testimonial)
    db.commit()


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


def create_blog_post(db: Session, post_in: schemas.BlogPostCreate) -> models.BlogPost:
    db_obj = models.BlogPost(
        title=post_in.title,
        image_url=post_in.image_url,
        tag=post_in.tag,
        url=post_in.url,
        published_at=datetime.datetime.now(datetime.timezone.utc)
    )
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def update_blog_post(db: Session, post: models.BlogPost, post_in: schemas.BlogPostUpdate) -> models.BlogPost:
    if post_in.title is not None:
        post.title = post_in.title
    if post_in.image_url is not None:
        post.image_url = post_in.image_url
    if post_in.tag is not None:
        post.tag = post_in.tag
    if post_in.url is not None:
        post.url = post_in.url
    db.commit()
    db.refresh(post)
    return post


def delete_blog_post(db: Session, post: models.BlogPost):
    db.delete(post)
    db.commit()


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


def create_news_article(db: Session, news_in: schemas.NewsArticleCreate) -> models.NewsArticle:
    db_obj = models.NewsArticle(
        title=news_in.title,
        body=news_in.body,
        image_url=news_in.image_url,
        url=news_in.url,
        published_at=datetime.datetime.now(datetime.timezone.utc)
    )
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def update_news_article(db: Session, article: models.NewsArticle, news_in: schemas.NewsArticleUpdate) -> models.NewsArticle:
    if news_in.title is not None:
        article.title = news_in.title
    if news_in.body is not None:
        article.body = news_in.body
    if news_in.image_url is not None:
        article.image_url = news_in.image_url
    if news_in.url is not None:
        article.url = news_in.url
    db.commit()
    db.refresh(article)
    return article


def delete_news_article(db: Session, article: models.NewsArticle):
    db.delete(article)
    db.commit()


# ---------------------------------------------------------------------------
# Events info
# ---------------------------------------------------------------------------


def get_events_info(db: Session, lang: str = "ENG") -> dict:
    categories = db.query(models.EventCategory).filter(models.EventCategory.language == lang).order_by(models.EventCategory.sort_order).all()
    offers = db.query(models.EventOffer).filter(models.EventOffer.language == lang).order_by(models.EventOffer.sort_order).all()
    steps = db.query(models.EventProcessStep).filter(models.EventProcessStep.language == lang).order_by(models.EventProcessStep.sort_order).all()
    
    # Fallback to English ("ENG") if translation content lists are empty
    if lang != "ENG" and not categories and not offers and not steps:
        categories = db.query(models.EventCategory).filter(models.EventCategory.language == "ENG").order_by(models.EventCategory.sort_order).all()
        offers = db.query(models.EventOffer).filter(models.EventOffer.language == "ENG").order_by(models.EventOffer.sort_order).all()
        steps = db.query(models.EventProcessStep).filter(models.EventProcessStep.language == "ENG").order_by(models.EventProcessStep.sort_order).all()

    return {
        "categories": [
            {
                "title": c.title,
                "body": c.body,
                "images": [url.strip() for url in c.image_urls.split(",") if url.strip()] if c.image_urls else [],
            }
            for c in categories
        ],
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


def update_stats(db: Session, stats_in: schemas.StatsUpdate) -> dict:
    stats_data = {
        "collaborators": str(stats_in.collaborators),
        "cities": str(stats_in.cities),
        "countries": str(stats_in.countries),
        "personsperyear": str(stats_in.personsPerYear),
        "clients": str(stats_in.clients),
    }
    rows = db.query(models.CompanyStat).all()
    rows_by_label = {row.label.strip().lower().replace(" ", ""): row for row in rows}
    for label, val_str in stats_data.items():
        if label in rows_by_label:
            rows_by_label[label].value = val_str
        else:
            new_stat = models.CompanyStat(label=label, value=val_str)
            db.add(new_stat)
    db.commit()
    return get_stats(db)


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


# Event Categories
def create_event_category(db: Session, cat_in: schemas.EventCategoryCreate) -> models.EventCategory:
    cat = models.EventCategory(
        title=cat_in.title,
        body=cat_in.body,
        sort_order=cat_in.sort_order,
        image_urls=cat_in.image_urls,
        language=cat_in.language,
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return cat


def update_event_category(db: Session, cat: models.EventCategory, cat_in: schemas.EventCategoryUpdate) -> models.EventCategory:
    if cat_in.title is not None:
        cat.title = cat_in.title
    if cat_in.body is not None:
        cat.body = cat_in.body
    if cat_in.sort_order is not None:
        cat.sort_order = cat_in.sort_order
    if cat_in.image_urls is not None:
        cat.image_urls = cat_in.image_urls
    if cat_in.language is not None:
        cat.language = cat_in.language
    db.commit()
    db.refresh(cat)
    return cat


def delete_event_category(db: Session, cat: models.EventCategory) -> None:
    db.delete(cat)
    db.commit()


# Event Offers
def create_event_offer(db: Session, offer_in: schemas.EventOfferCreate) -> models.EventOffer:
    offer = models.EventOffer(
        title=offer_in.title,
        body=offer_in.body,
        sort_order=offer_in.sort_order,
        language=offer_in.language,
    )
    db.add(offer)
    db.commit()
    db.refresh(offer)
    return offer


def update_event_offer(db: Session, offer: models.EventOffer, offer_in: schemas.EventOfferUpdate) -> models.EventOffer:
    if offer_in.title is not None:
        offer.title = offer_in.title
    if offer_in.body is not None:
        offer.body = offer_in.body
    if offer_in.sort_order is not None:
        offer.sort_order = offer_in.sort_order
    if offer_in.language is not None:
        offer.language = offer_in.language
    db.commit()
    db.refresh(offer)
    return offer


def delete_event_offer(db: Session, offer: models.EventOffer) -> None:
    db.delete(offer)
    db.commit()


# Event Process Steps
def create_event_process_step(db: Session, step_in: schemas.EventProcessStepCreate) -> models.EventProcessStep:
    step = models.EventProcessStep(
        step_number=step_in.step_number,
        title=step_in.title,
        body=step_in.body,
        sort_order=step_in.sort_order,
        language=step_in.language,
    )
    db.add(step)
    db.commit()
    db.refresh(step)
    return step


def update_event_process_step(db: Session, step: models.EventProcessStep, step_in: schemas.EventProcessStepUpdate) -> models.EventProcessStep:
    if step_in.step_number is not None:
        step.step_number = step_in.step_number
    if step_in.title is not None:
        step.title = step_in.title
    if step_in.body is not None:
        step.body = step_in.body
    if step_in.sort_order is not None:
        step.sort_order = step_in.sort_order
    if step_in.language is not None:
        step.language = step_in.language
    db.commit()
    db.refresh(step)
    return step


def delete_event_process_step(db: Session, step: models.EventProcessStep) -> None:
    db.delete(step)
    db.commit()


# Page Galleries
def get_page_gallery(db: Session, page_slug: str) -> models.PageGallery | None:
    return db.query(models.PageGallery).filter(models.PageGallery.page_slug == page_slug).first()


def get_or_create_page_gallery(db: Session, page_slug: str) -> models.PageGallery:
    gallery = get_page_gallery(db, page_slug)
    if not gallery:
        gallery = models.PageGallery(page_slug=page_slug, image_urls="")
        db.add(gallery)
        db.commit()
        db.refresh(gallery)
    return gallery


def update_page_gallery(db: Session, gallery: models.PageGallery, image_urls: str) -> models.PageGallery:
    gallery.image_urls = image_urls
    db.commit()
    db.refresh(gallery)
    return gallery


def list_cms_pages(db: Session) -> list[models.CmsPage]:
    return db.query(models.CmsPage).order_by(models.CmsPage.slug).all()


def get_cms_page(db: Session, slug: str) -> models.CmsPage | None:
    return db.query(models.CmsPage).filter(models.CmsPage.slug == slug).first()


def get_or_create_cms_page(db: Session, slug: str, title: str | None = None) -> models.CmsPage:
    page = get_cms_page(db, slug)
    if page:
        return page
    page = models.CmsPage(slug=slug, title=title)
    db.add(page)
    db.commit()
    db.refresh(page)
    return page


def upsert_cms_section(db: Session, page: models.CmsPage, section_key: str, data: dict) -> models.CmsSection:
    section = (
        db.query(models.CmsSection)
        .filter(models.CmsSection.page_id == page.id, models.CmsSection.section_key == section_key)
        .first()
    )
    if section:
        for k, v in data.items():
            if v is not None:
                setattr(section, k, v)
    else:
        section = models.CmsSection(page_id=page.id, section_key=section_key, **{k: v for k, v in data.items() if v is not None})
        db.add(section)
    db.commit()
    db.refresh(section)
    return section


def get_or_create_cms_section(db: Session, page: models.CmsPage, section_key: str) -> models.CmsSection:
    section = (
        db.query(models.CmsSection)
        .filter(models.CmsSection.page_id == page.id, models.CmsSection.section_key == section_key)
        .first()
    )
    if section:
        return section
    section = models.CmsSection(page_id=page.id, section_key=section_key)
    db.add(section)
    db.commit()
    db.refresh(section)
    return section


def get_cms_section_item(db: Session, item_id: int) -> models.CmsSectionItem | None:
    return db.query(models.CmsSectionItem).filter(models.CmsSectionItem.id == item_id).first()


def create_cms_section_item(db: Session, section: models.CmsSection, data: dict) -> models.CmsSectionItem:
    if data.get("sort_order") is None:
        count = db.query(models.CmsSectionItem).filter(models.CmsSectionItem.section_id == section.id).count()
        data = {**data, "sort_order": count}
    item = models.CmsSectionItem(section_id=section.id, **{k: v for k, v in data.items() if v is not None})
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def update_cms_section_item(db: Session, item: models.CmsSectionItem, data: dict) -> models.CmsSectionItem:
    for k, v in data.items():
        if v is not None:
            setattr(item, k, v)
    db.commit()
    db.refresh(item)
    return item


def delete_cms_section_item(db: Session, item: models.CmsSectionItem):
    db.delete(item)
    db.commit()


def list_cms_forms(db: Session) -> list[models.CmsForm]:
    return db.query(models.CmsForm).order_by(models.CmsForm.form_key).all()


def get_cms_form(db: Session, form_key: str) -> models.CmsForm | None:
    return db.query(models.CmsForm).filter(models.CmsForm.form_key == form_key).first()


def get_or_create_cms_form(db: Session, form_key: str, title: str | None = None) -> models.CmsForm:
    form = get_cms_form(db, form_key)
    if form:
        return form
    form = models.CmsForm(form_key=form_key, title=title)
    db.add(form)
    db.commit()
    db.refresh(form)
    return form


def get_cms_form_field(db: Session, field_id: int) -> models.CmsFormField | None:
    return db.query(models.CmsFormField).filter(models.CmsFormField.id == field_id).first()


def create_cms_form_field(db: Session, form: models.CmsForm, data: dict) -> models.CmsFormField:
    import json
    data = dict(data)
    if "options" in data:
        opts = data.pop("options")
        data["options_json"] = json.dumps(opts) if opts is not None else None
    if data.get("sort_order") is None:
        count = db.query(models.CmsFormField).filter(models.CmsFormField.form_id == form.id).count()
        data["sort_order"] = count
    field = models.CmsFormField(form_id=form.id, **{k: v for k, v in data.items() if v is not None})
    db.add(field)
    db.commit()
    db.refresh(field)
    return field


def update_cms_form_field(db: Session, field: models.CmsFormField, data: dict) -> models.CmsFormField:
    import json
    data = dict(data)
    if "options" in data:
        opts = data.pop("options")
        data["options_json"] = json.dumps(opts) if opts is not None else None
    for k, v in data.items():
        if v is not None:
            setattr(field, k, v)
    db.commit()
    db.refresh(field)
    return field


def delete_cms_form_field(db: Session, field: models.CmsFormField):
    db.delete(field)
    db.commit()


# ---------------------------------------------------------------------------
# Image uploads (Cloudinary)
# ---------------------------------------------------------------------------


def upload_image(request, file_bytes: bytes, filename: str) -> str:
    import os
    import uuid
    ext = os.path.splitext(filename)[1].lower()
    if not ext:
        ext = ".jpg"
    unique_name = f"{uuid.uuid4().hex}{ext}"
    upload_dir = "uploads"
    os.makedirs(upload_dir, exist_ok=True)
    file_path = os.path.join(upload_dir, unique_name)
    with open(file_path, "wb") as f:
        f.write(file_bytes)
    host = request.headers.get("host", "localhost:8000")
    proto = request.headers.get("x-forwarded-proto", "http")
    return f"{proto}://{host}/uploads/{unique_name}"

