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
        "is_bookable": getattr(destination, "is_bookable", True),
        "vat_rate": getattr(destination, "vat_rate", 21.0 if (destination.country and destination.country.name.lower() == "spain") else 0.0),
        "base_price_4h": getattr(destination, "base_price_4h", 350.0),
        "base_price_8h": getattr(destination, "base_price_8h", 700.0),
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
    if total > 0:
        if limit is not None:
            query = query.limit(limit)
        return query.all(), total

    # Fallback to querying we_travel.blog_posts dataset
    try:
        from sqlalchemy import text
        sql = "SELECT id, title, cover_image, categories, published_at, slug, body, excerpt, tags, author_name FROM we_travel.blog_posts WHERE is_published = true ORDER BY published_at DESC NULLS LAST"
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
        result = db.execute(text(sql)).fetchall()
        count_res = db.execute(text("SELECT COUNT(*) FROM we_travel.blog_posts WHERE is_published = true")).scalar() or 0
        items = []
        for r in result:
            items.append({
                "id": str(r[0]),
                "title": r[1] or "",
                "image": r[2] or "https://images.unsplash.com/photo-1513694203232-719a280e022f?w=800&auto=format&fit=crop",
                "tag": r[3] or "Guide",
                "url": "#",
                "publishedAt": r[4],
                "slug": r[5] or "",
                "body": r[6] or "",
                "excerpt": r[7] or "",
                "tags": r[8] or "",
                "author_name": r[9] or "Artchitectours",
                "cover_image": r[2] or "https://images.unsplash.com/photo-1513694203232-719a280e022f?w=800&auto=format&fit=crop",
                "categories": r[3] or "Guide"
            })
        return items, count_res
    except Exception as e:
        print(f"[Warning] Failed to query we_travel.blog_posts fallback: {e}")
        return [], 0


def blog_post_to_out(post) -> dict:
    if isinstance(post, dict):
        return post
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


def _inquiry_extra_fields(inquiry_in: schemas.InquiryCreate) -> str | None:
    """JSON for tours.inquiries.extra_fields: the data that has no column of
    its own. None when there is nothing to keep."""
    import json

    extra: dict = {}
    for key in ("phone", "country"):
        value = (getattr(inquiry_in, key, None) or "").strip()
        if value:
            extra[key] = value
    if getattr(inquiry_in, "subscribeNewsletter", False):
        extra["subscribeNewsletter"] = True
    fields = {
        str(k)[:64]: v for k, v in list((getattr(inquiry_in, "fields", None) or {}).items())[:40]
        if v not in (None, "", [], {}) and not isinstance(v, dict)
    }
    if fields:
        extra["fields"] = fields
    return json.dumps(extra, ensure_ascii=False, default=str) if extra else None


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
        # cf261126 contact-data: language and the structured extra data
        # (phone, country, newsletter choice, admin-added form fields).
        language=(inquiry_in.language or "")[:30] or None,
        extra_fields=_inquiry_extra_fields(inquiry_in),
        # Form fields 01/12: own columns (extra_fields keeps them for older readers).
        phone=(inquiry_in.phone or "").strip()[:60] or None,
        country=(inquiry_in.country or "").strip()[:120] or None,
        subscribe_newsletter=bool(inquiry_in.subscribeNewsletter),
        privacy_consent=inquiry_in.privacyConsent,
        privacy_consent_at=datetime.datetime.now(datetime.timezone.utc) if inquiry_in.privacyConsent else None,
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


# Fixed, hand-written language names per site language (§4.4). Order: EN, ES, FR, PT, CA.
_LANGUAGE_FIELD_NAMES = {"language", "preferredLanguage", "preferred_language"}
_LANGUAGE_NAMES = [
    {"ENG": "English", "ESP": "Inglés", "FRA": "Anglais", "PORT": "Inglês", "CAT": "Anglès"},
    {"ENG": "Spanish", "ESP": "Español", "FRA": "Espagnol", "PORT": "Espanhol", "CAT": "Castellà"},
    {"ENG": "French", "ESP": "Francés", "FRA": "Français", "PORT": "Francês", "CAT": "Francès"},
    {"ENG": "Portuguese", "ESP": "Portugués", "FRA": "Portugais", "PORT": "Português", "CAT": "Portuguès"},
    {"ENG": "Catalan", "ESP": "Catalán", "FRA": "Catalan", "PORT": "Catalão", "CAT": "Català"},
]
_LANGUAGE_FIELD_LABEL = {"ESP": "Idioma preferido", "FRA": "Langue préférée", "PORT": "Idioma preferido", "CAT": "Idioma preferit"}


def _has_own_text(row, eng_values: dict) -> bool:
    """True when a language row carries text of its own: a title/subtitle/body
    that is not empty and is not just the English text (older code saved a copy
    of the English text into the language row when the page was read)."""
    if row is None:
        return False
    for field, eng_value in eng_values.items():
        value = getattr(row, field, None)
        if value and str(value).strip() and value != eng_value:
            return True
    return False


def get_translated_page_dict(db: Session, page: models.CmsPage, lang: str) -> dict:
    from . import translator
    # City pages (§3.1): never machine translated, and nothing is written while
    # reading (audit 30/11 B3). A language with no text of its own gets the
    # English text as a fallback, marked is_fallback / fallback_lang, so the
    # website isn't blank and the Admin shows the language fields as empty.
    protect = _protects_translations(page.slug)
    if protect:
        translator = _NoMachineTranslation  # noqa: F811 — §3.1, see _protects_translations
    lang_code = lang.strip().upper()
    sections_out = []
    
    for sec in page.sections:
        title = None
        subtitle = None
        body = None
        image_url = None
        is_fallback = False
        
        trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language=lang_code).first()
        eng_trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language="ENG").first()
        eng_title = eng_trans.title if eng_trans else sec.title
        eng_subtitle = eng_trans.subtitle if eng_trans else sec.subtitle
        eng_body = eng_trans.body if eng_trans else sec.body
        eng_image = eng_trans.image_url if (eng_trans and eng_trans.image_url is not None) else sec.image_url

        if protect:
            image_url = trans.image_url if (trans and trans.image_url is not None) else eng_image
            if lang_code == "ENG" or _has_own_text(trans, {"title": eng_title, "subtitle": eng_subtitle, "body": eng_body}):
                title = trans.title if trans else eng_title
                subtitle = trans.subtitle if trans else eng_subtitle
                body = trans.body if trans else eng_body
            else:
                title, subtitle, body = eng_title, eng_subtitle, eng_body
                is_fallback = True
        elif trans:
            title = trans.title
            subtitle = trans.subtitle
            body = trans.body
            image_url = trans.image_url if trans.image_url is not None else eng_image

            # Backfill/repair any missing translation fields from ENG
            if lang_code != "ENG":
                needs_update = False
                if (not title or title == eng_title) and eng_title:
                    translated_title = translator.translate_text(eng_title, lang_code)
                    if translated_title and translated_title != eng_title:
                        title = translated_title
                        trans.title = title
                        needs_update = True
                if (not subtitle or subtitle == eng_subtitle) and eng_subtitle:
                    translated_subtitle = translator.translate_text(eng_subtitle, lang_code)
                    if translated_subtitle and translated_subtitle != eng_subtitle:
                        subtitle = translated_subtitle
                        trans.subtitle = subtitle
                        needs_update = True
                if (not body or body == eng_body) and eng_body:
                    translated_body = translator.translate_text(eng_body, lang_code)
                    if translated_body and translated_body != eng_body:
                        body = translated_body
                        trans.body = body
                        needs_update = True
                if needs_update:
                    try:
                        db.commit()
                    except Exception:
                        db.rollback()
        else:
            # First time fetch: translate from ENG
            if lang_code == "ENG":
                title = eng_title
                subtitle = eng_subtitle
                body = eng_body
                image_url = eng_image
                
                # Auto save ENG row if it was missing
                new_trans = models.CmsSectionTranslation(
                    section_id=sec.id,
                    language="ENG",
                    title=title,
                    subtitle=subtitle,
                    body=body,
                    image_url=image_url
                )
                db.add(new_trans)
                try:
                    db.commit()
                except Exception:
                    db.rollback()
            else:
                title = translator.translate_text(eng_title, lang_code) if eng_title else None
                subtitle = translator.translate_text(eng_subtitle, lang_code) if eng_subtitle else None
                body = translator.translate_text(eng_body, lang_code) if eng_body else None
                image_url = eng_image
                
                # Save first-time translation
                new_trans = models.CmsSectionTranslation(
                    section_id=sec.id,
                    language=lang_code,
                    title=title,
                    subtitle=subtitle,
                    body=body,
                    image_url=image_url
                )
                db.add(new_trans)
                try:
                    db.commit()
                except Exception:
                    db.rollback()
        
        items_out = []
        for item in sec.items:
            item_is_fallback = False
            it_trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language=lang_code).first()
            eng_it = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language="ENG").first()
            eng_it_title = eng_it.title if eng_it else item.title
            eng_it_subtitle = eng_it.subtitle if eng_it else item.subtitle
            eng_it_body = eng_it.body if eng_it else item.body
            eng_it_image = eng_it.image_url if (eng_it and eng_it.image_url is not None) else item.image_url
            eng_it_link = eng_it.link_url if (eng_it and eng_it.link_url is not None) else item.link_url

            if protect:
                # Same rule as the section above: no write, English as fallback.
                item_image = it_trans.image_url if (it_trans and it_trans.image_url is not None) else eng_it_image
                item_link = it_trans.link_url if (it_trans and it_trans.link_url is not None) else eng_it_link
                if lang_code == "ENG" or _has_own_text(it_trans, {"title": eng_it_title, "subtitle": eng_it_subtitle, "body": eng_it_body}):
                    item_title = it_trans.title if it_trans else eng_it_title
                    item_subtitle = it_trans.subtitle if it_trans else eng_it_subtitle
                    item_body = it_trans.body if it_trans else eng_it_body
                else:
                    item_title, item_subtitle, item_body = eng_it_title, eng_it_subtitle, eng_it_body
                    item_is_fallback = True
            elif it_trans:
                item_title = it_trans.title
                item_subtitle = it_trans.subtitle
                item_body = it_trans.body
                item_image = it_trans.image_url if it_trans.image_url is not None else eng_it_image
                item_link = it_trans.link_url if it_trans.link_url is not None else eng_it_link

                # Backfill/repair any missing translation fields from ENG
                if lang_code != "ENG":
                    needs_it_update = False
                    if (not item_title or item_title == eng_it_title) and eng_it_title:
                        translated_title = translator.translate_text(eng_it_title, lang_code)
                        if translated_title and translated_title != eng_it_title:
                            item_title = translated_title
                            it_trans.title = item_title
                            needs_it_update = True
                    if (not item_subtitle or item_subtitle == eng_it_subtitle) and eng_it_subtitle:
                        translated_subtitle = translator.translate_text(eng_it_subtitle, lang_code)
                        if translated_subtitle and translated_subtitle != eng_it_subtitle:
                            item_subtitle = translated_subtitle
                            it_trans.subtitle = item_subtitle
                            needs_it_update = True
                    if (not item_body or item_body == eng_it_body) and eng_it_body:
                        translated_body = translator.translate_text(eng_it_body, lang_code)
                        if translated_body and translated_body != eng_it_body:
                            item_body = translated_body
                            it_trans.body = item_body
                            needs_it_update = True
                    if needs_it_update:
                        try:
                            db.commit()
                        except Exception:
                            db.rollback()
            else:
                # First time fetch: translate from ENG
                if lang_code == "ENG":
                    item_title = eng_it_title
                    item_subtitle = eng_it_subtitle
                    item_body = eng_it_body
                    item_image = eng_it_image
                    item_link = eng_it_link
                    
                    # Auto save ENG row if it was missing
                    new_it_trans = models.CmsSectionItemTranslation(
                        item_id=item.id,
                        language="ENG",
                        title=item_title,
                        subtitle=item_subtitle,
                        body=item_body,
                        image_url=item_image,
                        link_url=item_link
                    )
                    db.add(new_it_trans)
                    try:
                        db.commit()
                    except Exception:
                        db.rollback()
                else:
                    item_title = translator.translate_text(eng_it_title, lang_code) if eng_it_title else None
                    item_subtitle = translator.translate_text(eng_it_subtitle, lang_code) if eng_it_subtitle else None
                    item_body = translator.translate_text(eng_it_body, lang_code) if eng_it_body else None
                    item_image = eng_it_image
                    item_link = eng_it_link
                    
                    # Save first-time translation
                    new_it_trans = models.CmsSectionItemTranslation(
                        item_id=item.id,
                        language=lang_code,
                        title=item_title,
                        subtitle=item_subtitle,
                        body=item_body,
                        image_url=item_image,
                        link_url=item_link
                    )
                    db.add(new_it_trans)
                    try:
                        db.commit()
                    except Exception:
                        db.rollback()
            
            items_out.append({
                "id": item.id,
                "title": item_title,
                "subtitle": item_subtitle,
                "body": item_body,
                "image_url": item_image,
                "link_url": item_link,
                "sort_order": item.sort_order,
                "is_fallback": item_is_fallback,
                "fallback_lang": "ENG" if item_is_fallback else None,
            })
            
        sections_out.append({
            "id": sec.id,
            "section_key": sec.section_key,
            "title": title,
            "subtitle": subtitle,
            "body": body,
            "image_url": image_url,
            "media_json": getattr(sec, "media_json", None),
            "sort_order": sec.sort_order if sec.sort_order is not None else 0,
            "is_fallback": is_fallback,
            "fallback_lang": "ENG" if is_fallback else None,
            "items": items_out
        })
        
    return {
        "id": page.id,
        "slug": page.slug,
        "title": page.title,
        "is_published": page.is_published,
        "sections": sections_out
    }


# Client feedback 23/11 §3.1: city pages (CMS slug "destination-<slug>") carry the
# original text of each language domain (artchitectours.com / .es / .fr / …).
# They are never machine translated — not when English is saved and not when a
# language is read — so an imported or hand-written text is never overwritten.
def _protects_translations(page_slug: str | None) -> bool:
    return bool(page_slug) and str(page_slug).startswith(("city-", "destination-"))


def _auto_value(current, new_value, source_value, other_lang, translator, protect: bool):
    if protect:
        # City pages are never machine translated: a language without its own
        # text stays empty (editable in the Admin Portal) and the website shows
        # the original English text instead.
        return current
    return translator.translate_text(source_value, other_lang) if source_value else source_value


class _NoMachineTranslation:
    """Stand-in translator for protected (city) pages: returns the input unchanged,
    so the read-time 'backfill' below never stores a machine translation."""

    @staticmethod
    def translate_text(text, *_args, **_kwargs):
        return text

def upsert_cms_section(db: Session, page: models.CmsPage, section_key: str, data: dict, lang: str = "ENG", translate: bool = True) -> models.CmsSection:
    lang_code = lang.strip().upper()
    section = (
        db.query(models.CmsSection)
        .filter(models.CmsSection.page_id == page.id, models.CmsSection.section_key == section_key)
        .first()
    )
    if not section:
        section = models.CmsSection(page_id=page.id, section_key=section_key)
        db.add(section)
        db.commit()
        db.refresh(section)
        
    # Non-translatable fields updated on parent (only if ENG is edited to preserve it as default/legacy fallback)
    if "image_url" in data and lang_code == "ENG":
        section.image_url = data["image_url"]
    if "media_json" in data:
        if hasattr(section, "media_json"):
            section.media_json = data["media_json"]
    if "sort_order" in data:
        section.sort_order = data["sort_order"]
    db.commit()
    
    # Save/Update translation row
    trans = db.query(models.CmsSectionTranslation).filter_by(section_id=section.id, language=lang_code).first()
    if not trans:
        trans = models.CmsSectionTranslation(section_id=section.id, language=lang_code)
        db.add(trans)
        
    if "title" in data:
        trans.title = data["title"]
        if lang_code == "ENG":
            section.title = data["title"]
    if "subtitle" in data:
        trans.subtitle = data["subtitle"]
        if lang_code == "ENG":
            section.subtitle = data["subtitle"]
    if "body" in data:
        trans.body = data["body"]
        if lang_code == "ENG":
            section.body = data["body"]
    if "image_url" in data:
        trans.image_url = data["image_url"]
            
    db.commit()
    db.refresh(section)

    # Auto translate to other languages if ENG is edited
    if lang_code == "ENG" and translate:
        try:
            from . import translator
            protect = _protects_translations(page.slug)
            for other_lang in ["ESP", "FRA", "PORT", "CAT"]:
                other_trans = db.query(models.CmsSectionTranslation).filter_by(section_id=section.id, language=other_lang).first()
                if not other_trans:
                    other_trans = models.CmsSectionTranslation(section_id=section.id, language=other_lang)
                    db.add(other_trans)
                for field in ("title", "subtitle", "body"):
                    if field in data:
                        setattr(other_trans, field, _auto_value(getattr(other_trans, field), None, data[field], other_lang, translator, protect))
                if "image_url" in data and not (protect and other_trans.image_url):
                    other_trans.image_url = data["image_url"]
            db.commit()
        except Exception:
            db.rollback()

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


def create_cms_section_item(db: Session, section: models.CmsSection, data: dict, lang: str = "ENG") -> models.CmsSectionItem:
    lang_code = lang.strip().upper()
    if data.get("sort_order") is None:
        count = db.query(models.CmsSectionItem).filter(models.CmsSectionItem.section_id == section.id).count()
        data = {**data, "sort_order": count}
    
    parent_data = {
        "section_id": section.id,
        "image_url": data.get("image_url") if lang_code == "ENG" else None,
        "link_url": data.get("link_url") if lang_code == "ENG" else None,
        "sort_order": data.get("sort_order", 0)
    }
    item = models.CmsSectionItem(**parent_data)
    db.add(item)
    db.commit()
    db.refresh(item)
    
    # Save/Update translation row
    trans = models.CmsSectionItemTranslation(
        item_id=item.id,
        language=lang_code,
        title=data.get("title"),
        subtitle=data.get("subtitle"),
        body=data.get("body"),
        image_url=data.get("image_url"),
        link_url=data.get("link_url")
    )
    db.add(trans)
    
    # Legacy save on parent if English
    if lang_code == "ENG":
        item.title = data.get("title")
        item.subtitle = data.get("subtitle")
        item.body = data.get("body")
        item.image_url = data.get("image_url")
        item.link_url = data.get("link_url")
    # Commit the item's own text BEFORE the machine translations: a failed
    # translation call used to roll back the English text as well (follow-up
    # 24/11 — new marquee phrases were stored empty).
    db.commit()

    if lang_code == "ENG":
        # Pre-translate to other languages (never on city pages — §3.1)
        page = db.query(models.CmsPage).filter(models.CmsPage.id == section.page_id).first()
        try:
            from . import translator
            for other_lang in ([] if _protects_translations(page.slug if page else None) else ["ESP", "FRA", "PORT", "CAT"]):
                other_trans = models.CmsSectionItemTranslation(
                    item_id=item.id,
                    language=other_lang,
                    title=translator.translate_text(data.get("title"), other_lang) if data.get("title") else data.get("title"),
                    subtitle=translator.translate_text(data.get("subtitle"), other_lang) if data.get("subtitle") else data.get("subtitle"),
                    body=translator.translate_text(data.get("body"), other_lang) if data.get("body") else data.get("body"),
                    image_url=data.get("image_url"),
                    link_url=data.get("link_url")
                )
                db.add(other_trans)
            db.commit()
        except Exception:
            db.rollback()
        
    db.commit()
    db.refresh(item)
    return item


def update_cms_section_item(db: Session, item: models.CmsSectionItem, data: dict, lang: str = "ENG") -> models.CmsSectionItem:
    lang_code = lang.strip().upper()
    if "image_url" in data and lang_code == "ENG":
        item.image_url = data["image_url"]
    if "link_url" in data and lang_code == "ENG":
        item.link_url = data["link_url"]
    if "sort_order" in data:
        item.sort_order = data["sort_order"]
    db.commit()
    
    trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language=lang_code).first()
    if not trans:
        trans = models.CmsSectionItemTranslation(item_id=item.id, language=lang_code)
        db.add(trans)
        
    if "title" in data:
        trans.title = data["title"]
        if lang_code == "ENG":
            item.title = data["title"]
    if "subtitle" in data:
        trans.subtitle = data["subtitle"]
        if lang_code == "ENG":
            item.subtitle = data["subtitle"]
    if "body" in data:
        trans.body = data["body"]
        if lang_code == "ENG":
            item.body = data["body"]
    if "image_url" in data:
        trans.image_url = data["image_url"]
    if "link_url" in data:
        trans.link_url = data["link_url"]
            
    db.commit()

    # Pre-translate to other languages if ENG is updated
    if lang_code == "ENG":
        try:
            from . import translator
            section = db.query(models.CmsSection).filter(models.CmsSection.id == item.section_id).first()
            page = db.query(models.CmsPage).filter(models.CmsPage.id == section.page_id).first() if section else None
            protect = _protects_translations(page.slug if page else None)
            for other_lang in ["ESP", "FRA", "PORT", "CAT"]:
                other_trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language=other_lang).first()
                if not other_trans:
                    other_trans = models.CmsSectionItemTranslation(item_id=item.id, language=other_lang)
                    db.add(other_trans)
                for field in ("title", "subtitle", "body"):
                    if field in data:
                        setattr(other_trans, field, _auto_value(getattr(other_trans, field), None, data[field], other_lang, translator, protect))
                if "image_url" in data and not (protect and other_trans.image_url):
                    other_trans.image_url = data["image_url"]
                if "link_url" in data and not (protect and other_trans.link_url):
                    other_trans.link_url = data["link_url"]
            db.commit()
        except Exception:
            db.rollback()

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
# Decoupled Forms & Translations CRUD (Tours Portal)
# ---------------------------------------------------------------------------

def get_decoupled_models(form_key: str):
    mapping = {
        "contact": (models.FormContactField, models.FormContactFieldTranslation),
        "newsletter": (models.FormNewsletterField, models.FormNewsletterFieldTranslation),
        "event": (models.FormNewsletterField, models.FormNewsletterFieldTranslation),
        "tailor-made": (models.FormTailorMadeField, models.FormTailorMadeFieldTranslation),
        "tour-package": (models.FormTourPackageField, models.FormTourPackageFieldTranslation),
        "workshop": (models.FormWorkshopField, models.FormWorkshopFieldTranslation),
        "talk": (models.FormTalkField, models.FormTalkFieldTranslation)
    }
    return mapping.get(form_key)


def list_decoupled_forms(db: Session, lang: str = "ENG") -> list[dict]:
    form_keys = ["contact", "newsletter", "tailor-made", "tour-package", "workshop", "talk"]
    res = []
    for k in form_keys:
        f = get_decoupled_form(db, k, lang)
        if f:
            res.append(f)
    return res


def get_decoupled_form(db: Session, form_key: str, lang: str = "ENG") -> dict | None:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return None
    field_model, trans_model = models_pair
    
    titles = {
        "contact": "Contact Form",
        "newsletter": "Newsletter Subscription Form",
        "event": "Newsletter Subscription Form",
        "tailor-made": "Tailor Made Tours Form",
        "tour-package": "Tour Packages Form",
        "workshop": "Workshops Form",
        "talk": "Talks Form"
    }
    
    lang_code = lang.strip().upper()
    cms_form = db.query(models.CmsForm).filter(models.CmsForm.form_key == form_key).first()
    if cms_form and cms_form.title:
        title = cms_form.title
    else:
        title = titles.get(form_key, form_key.replace("-", " ").title())
    if lang_code != "ENG":
        from . import translator
        title = translator.translate_text(title, lang_code)
        
    fields = db.query(field_model).order_by(field_model.sort_order).all()
    fields_out = []
    
    for f in fields:
        label = f.label
        opts = f.options
        # Client feedback 23/11 §4.4: language names are fixed values, never
        # machine translated ("PORT" → "PUERTO", "CAT" → "GATO" in Spanish).
        if f.name in _LANGUAGE_FIELD_NAMES:
            fields_out.append({
                "id": f.id,
                "name": f.name,
                "label": _LANGUAGE_FIELD_LABEL.get(lang_code, "Preferred language") if lang_code != "ENG" else label,
                "field_type": f.field_type,
                "required": f.required,
                "options": [names.get(lang_code, names["ENG"]) for names in _LANGUAGE_NAMES],
                "sort_order": f.sort_order,
            })
            continue
        
        if lang_code != "ENG":
            trans = db.query(trans_model).filter_by(field_id=f.id, language=lang_code).first()
            if trans:
                label = trans.label
                opts = trans.options
            else:
                from . import translator
                label = translator.translate_text(f.label, lang_code)
                if f.options:
                    opts = [translator.translate_text(o, lang_code) for o in f.options]
                else:
                    opts = None
                
                import json
                new_trans = trans_model(
                    field_id=f.id,
                    language=lang_code,
                    label=label,
                    options_json=json.dumps(opts) if opts is not None else None
                )
                db.add(new_trans)
                try:
                    db.commit()
                except Exception:
                    db.rollback()
        
        fields_out.append({
            "id": f.id,
            "name": f.name,
            "label": label,
            "field_type": f.field_type,
            "required": f.required,
            "options": opts,
            "sort_order": f.sort_order
        })
        
    id_mapping = {
        "contact": 1,
        "newsletter": 2,
        "event": 2,
        "tailor-made": 3,
        "tour-package": 4,
        "workshop": 5,
        "talk": 6
    }
    return {
        "id": id_mapping.get(form_key, 999),
        "form_key": form_key,
        "title": title,
        "fields": fields_out
    }


def update_decoupled_form(db: Session, form_key: str, data: dict, lang: str = "ENG") -> dict | None:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return None
    lang_code = lang.strip().upper()
    cms_form = db.query(models.CmsForm).filter(models.CmsForm.form_key == form_key).first()
    if not cms_form:
        cms_form = models.CmsForm(form_key=form_key, title=data.get("title"))
        db.add(cms_form)
        db.commit()
        db.refresh(cms_form)
    else:
        if "title" in data and data["title"] is not None:
            cms_form.title = data["title"]
            db.commit()
            db.refresh(cms_form)
    return get_decoupled_form(db, form_key, lang_code)


def get_decoupled_field(db: Session, form_key: str, field_id: int) -> any:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return None
    field_model, _ = models_pair
    return db.query(field_model).filter(field_model.id == field_id).first()


def create_decoupled_field(db: Session, form_key: str, data: dict, lang: str = "ENG") -> any:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return None
    field_model, trans_model = models_pair
    
    import json
    data = dict(data)
    opts = data.pop("options", None)
    options_json = json.dumps(opts) if opts is not None else None
    
    if data.get("sort_order") is None:
        count = db.query(field_model).count()
        data["sort_order"] = count
        
    lang_code = lang.strip().upper()
    
    if lang_code == "ENG":
        field = field_model(
            name=data["name"],
            label=data["label"],
            field_type=data.get("field_type", "text"),
            required=data.get("required", False),
            options_json=options_json,
            sort_order=data["sort_order"]
        )
        db.add(field)
        db.commit()
        db.refresh(field)
        
        from . import translator
        for other_lang in ["ESP", "FRA", "PORT", "CAT"]:
            t_label = translator.translate_text(field.label, other_lang)
            t_opts = None
            if opts:
                t_opts = [translator.translate_text(o, other_lang) for o in opts]
            
            t_trans = trans_model(
                field_id=field.id,
                language=other_lang,
                label=t_label,
                options_json=json.dumps(t_opts) if t_opts is not None else None
            )
            db.add(t_trans)
        db.commit()
        return field
    else:
        field = field_model(
            name=data["name"],
            label=data["label"],
            field_type=data.get("field_type", "text"),
            required=data.get("required", False),
            options_json=options_json,
            sort_order=data["sort_order"]
        )
        db.add(field)
        db.commit()
        db.refresh(field)
        
        trans = trans_model(
            field_id=field.id,
            language=lang_code,
            label=data["label"],
            options_json=options_json
        )
        db.add(trans)
        db.commit()
        return field


def update_decoupled_field(db: Session, form_key: str, field_id: int, data: dict, lang: str = "ENG") -> any:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return None
    field_model, trans_model = models_pair
    field = db.query(field_model).filter(field_model.id == field_id).first()
    if not field:
        return None
        
    import json
    data = dict(data)
    opts = data.pop("options", None)
    options_json = json.dumps(opts) if opts is not None else None
    
    lang_code = lang.strip().upper()
    
    if lang_code == "ENG":
        if "name" in data and data["name"] is not None:
            field.name = data["name"]
        if "label" in data and data["label"] is not None:
            field.label = data["label"]
        if "field_type" in data and data["field_type"] is not None:
            field.field_type = data["field_type"]
        if "required" in data and data["required"] is not None:
            field.required = data["required"]
        if "sort_order" in data and data["sort_order"] is not None:
            field.sort_order = data["sort_order"]
        if opts is not None:
            field.options_json = options_json
            
        db.commit()
        db.refresh(field)
        
        from . import translator
        for other_lang in ["ESP", "FRA", "PORT", "CAT"]:
            trans = db.query(trans_model).filter_by(field_id=field.id, language=other_lang).first()
            if not trans:
                trans = trans_model(field_id=field.id, language=other_lang, label="")
                db.add(trans)
            
            if "label" in data and data["label"] is not None:
                trans.label = translator.translate_text(data["label"], other_lang)
            if opts is not None:
                t_opts = [translator.translate_text(o, other_lang) for o in opts]
                trans.options_json = json.dumps(t_opts)
        db.commit()
    else:
        if "name" in data and data["name"] is not None:
            field.name = data["name"]
        if "field_type" in data and data["field_type"] is not None:
            field.field_type = data["field_type"]
        if "required" in data and data["required"] is not None:
            field.required = data["required"]
        if "sort_order" in data and data["sort_order"] is not None:
            field.sort_order = data["sort_order"]
        db.commit()
        
        trans = db.query(trans_model).filter_by(field_id=field.id, language=lang_code).first()
        if not trans:
            trans = trans_model(
                field_id=field.id,
                language=lang_code,
                label=data.get("label", field.label),
                options_json=options_json if opts is not None else field.options_json
            )
            db.add(trans)
        else:
            if "label" in data and data["label"] is not None:
                trans.label = data["label"]
            if opts is not None:
                trans.options_json = options_json
        db.commit()
        
    return field


def delete_decoupled_field(db: Session, form_key: str, field_id: int) -> bool:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return False
    field_model, _ = models_pair
    field = db.query(field_model).filter(field_model.id == field_id).first()
    if not field:
        return False
    db.delete(field)
    db.commit()
    return True


# ---------------------------------------------------------------------------
# Image uploads (Cloudinary)
# ---------------------------------------------------------------------------


def upload_url(request, filename: str) -> str:
    """Public URL of a file in uploads/. Behind the HTTPS proxy the app sees
    plain http, which put http:// URLs in the CMS (mixed content on the sites,
    client feedback 04/12) — the forwarded scheme wins."""
    url = str(request.base_url) + "uploads/" + filename
    if request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https" and url.startswith("http://"):
        url = "https://" + url[len("http://"):]
    return url


def upload_image(request, file_bytes: bytes, filename: str) -> str:
    import os
    import uuid
    ext = os.path.splitext(filename)[1].lower()
    if not ext:
        ext = ".jpg"
    unique_fn = f"{uuid.uuid4().hex}{ext}"
    os.makedirs("uploads", exist_ok=True)
    full_path = os.path.join("uploads", unique_fn)
    with open(full_path, "wb") as f:
        f.write(file_bytes)
    return upload_url(request, unique_fn)

