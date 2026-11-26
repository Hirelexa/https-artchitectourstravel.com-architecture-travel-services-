from typing import List, Optional
from sqlalchemy.orm import Session, joinedload

from . import models, schemas

# Query fields on Trip that map 1:1 to a TripListItem.category value
LIST_CATEGORY_FIELDS = (
    "highlights",
    "hotels",
    "bookingConditions",
    "cancellation",
    "included",
    "notIncluded",
    "addons",
)


def _trip_query(db: Session):
    return db.query(models.TripListing).options(
        joinedload(models.TripListing.detail),
        joinedload(models.TripListing.program_days),
        joinedload(models.TripListing.list_items),
    )


def get_trips(
    db: Session,
    region: Optional[str] = None,
    status: Optional[str] = None,
    exclude: Optional[str] = None,
    limit: Optional[int] = None,
) -> List[models.TripListing]:
    query = db.query(models.TripListing)
    if region:
        query = query.filter(models.TripListing.region == region)
    if status:
        query = query.filter(models.TripListing.status == status)
    if exclude:
        query = query.filter(models.TripListing.slug != exclude)
    query = query.order_by(models.TripListing.created_at.desc())
    if limit:
        query = query.limit(limit)
    return query.all()


def count_trips(db: Session, region: Optional[str] = None, status: Optional[str] = None) -> int:
    query = db.query(models.TripListing)
    if region:
        query = query.filter(models.TripListing.region == region)
    if status:
        query = query.filter(models.TripListing.status == status)
    return query.count()


def get_trip_by_slug(db: Session, slug: str) -> Optional[models.TripListing]:
    return _trip_query(db).filter(models.TripListing.slug == slug).first()


def create_trip(
    db: Session,
    trip_in: schemas.TripCreateSchema,
    wetravel_uuid: Optional[str] = None,
    we_travel_trip_id: Optional[str] = None,
) -> models.TripListing:
    db_trip = models.TripListing(
        slug=trip_in.slug,
        destination=trip_in.destination,
        country=trip_in.country,
        region=trip_in.region,
        image_url=trip_in.image,
        month=trip_in.month,
        dates=trip_in.dates,
        price=trip_in.price,
        status=trip_in.status,
        duration=trip_in.duration,
        map_x=trip_in.map.x if trip_in.map else None,
        map_y=trip_in.map.y if trip_in.map else None,
        wetravel_uuid=wetravel_uuid,
        we_travel_trip_id=we_travel_trip_id,
    )
    db.add(db_trip)
    db.flush()

    db.add(models.TripDetail(
        trip_id=db_trip.id,
        intro=trip_in.intro,
        participants=trip_in.participants,
        highlights_tag=trip_in.highlightsTag,
    ))

    for i, day in enumerate(trip_in.program):
        db.add(models.TripProgramDay(
            trip_id=db_trip.id,
            date=day.date,
            title=day.title,
            body=day.body,
            sort_order=i,
        ))

    for category in LIST_CATEGORY_FIELDS:
        for i, body in enumerate(getattr(trip_in, category)):
            db.add(models.TripListItem(
                trip_id=db_trip.id,
                category=category,
                body=body,
                sort_order=i,
            ))

    db.commit()
    return get_trip_by_slug(db, db_trip.slug)


def update_trip(db: Session, trip: models.TripListing, trip_in: schemas.TripUpdateSchema) -> models.TripListing:
    plain_fields = ("destination", "country", "region", "month", "dates", "price", "status", "duration", "we_travel_trip_id")
    for field in plain_fields:
        value = getattr(trip_in, field)
        if value is not None:
            setattr(trip, field, value)
    if trip_in.image is not None:
        trip.image_url = trip_in.image
    if trip_in.map is not None:
        trip.map_x = trip_in.map.x
        trip.map_y = trip_in.map.y

    if trip_in.intro is not None or trip_in.participants is not None or trip_in.highlightsTag is not None:
        if trip.detail is None:
            trip.detail = models.TripDetail(trip_id=trip.id, intro="", participants="", highlights_tag="")
        if trip_in.intro is not None:
            trip.detail.intro = trip_in.intro
        if trip_in.participants is not None:
            trip.detail.participants = trip_in.participants
        if trip_in.highlightsTag is not None:
            trip.detail.highlights_tag = trip_in.highlightsTag

    if trip_in.program is not None:
        for day in list(trip.program_days):
            db.delete(day)
        db.flush()
        for i, day in enumerate(trip_in.program):
            db.add(models.TripProgramDay(trip_id=trip.id, date=day.date, title=day.title, body=day.body, sort_order=i))

    for category in LIST_CATEGORY_FIELDS:
        new_items = getattr(trip_in, category)
        if new_items is not None:
            for item in [li for li in trip.list_items if li.category == category]:
                db.delete(item)
            db.flush()
            for i, body in enumerate(new_items):
                db.add(models.TripListItem(trip_id=trip.id, category=category, body=body, sort_order=i))

    db.commit()
    return get_trip_by_slug(db, trip.slug)


def delete_trip(db: Session, trip: models.TripListing) -> None:
    db.delete(trip)
    db.commit()


def serialize_trip_summary(trip: models.TripListing) -> dict:
    return {
        "slug": trip.slug,
        "destination": trip.destination,
        "country": trip.country,
        "image": trip.image_url,
        "month": trip.month,
        "dates": trip.dates,
        "price": trip.price,
        "status": trip.status,
        "duration": trip.duration,
        "map": {"x": trip.map_x, "y": trip.map_y} if trip.map_x is not None and trip.map_y is not None else None,
        "wetravel_uuid": trip.wetravel_uuid,
        "we_travel_trip_id": trip.we_travel_trip_id,
    }


def serialize_trip_detail(trip: models.TripListing) -> dict:
    summary = serialize_trip_summary(trip)
    list_items_by_category = {category: [] for category in LIST_CATEGORY_FIELDS}
    for item in trip.list_items:
        list_items_by_category.setdefault(item.category, []).append(item.body)

    summary.update({
        "intro": trip.detail.intro if trip.detail else "",
        "participants": trip.detail.participants if trip.detail else "",
        "highlightsTag": trip.detail.highlights_tag if trip.detail else "",
        "program": [
            {"date": day.date, "title": day.title, "body": day.body}
            for day in trip.program_days
        ],
        **list_items_by_category,
    })
    return summary


def create_booking(db: Session, trip: models.TripListing, booking_in: schemas.BookingCreateSchema) -> models.TripBooking:
    db_booking = models.TripBooking(
        trip_id=trip.id,
        full_name=booking_in.name,
        email=booking_in.email,
        phone=booking_in.phone,
        travelers=booking_in.travelers,
        payment_method=booking_in.paymentMethod,
        payment_token=booking_in.paymentToken,
    )
    db.add(db_booking)
    db.commit()
    db.refresh(db_booking)
    return db_booking


# Client feedback 23/11 §4: the Tours website now says where an enquiry comes
# from ("Tours Website · contact", "Tours Website · tour-booking"…) instead of
# every enquiry being labelled "Trips Portal Inquiry". Only known prefixes are
# accepted so the column cannot be filled with arbitrary text.
_SOURCE_PREFIXES = ("Tours Website", "Trips Portal")


def _inquiry_source(client_value: Optional[str], default: Optional[str]) -> Optional[str]:
    value = (client_value or "").strip()
    if value and value.startswith(_SOURCE_PREFIXES):
        return value[:80]
    return default


def create_inquiry(
    db: Session, inquiry_in: schemas.InquiryCreateSchema, source: Optional[str] = None
) -> models.TripInquiry:
    db_inquiry = models.TripInquiry(
        first_name=inquiry_in.firstName,
        last_name=inquiry_in.lastName,
        email=inquiry_in.email,
        phone=inquiry_in.phone,
        destination=inquiry_in.destination,
        group_size=inquiry_in.groupSize,
        inquiry_type=inquiry_in.inquiryType,
        message=inquiry_in.message,
        language=inquiry_in.language,
        subscribe_newsletter=inquiry_in.subscribeNewsletter,
        interests=inquiry_in.interests,
        country=inquiry_in.country,
        favorite_destinations=inquiry_in.favorite_destinations,
        city=inquiry_in.city,
        preferred_date=inquiry_in.preferredDate,
        package_type=inquiry_in.packageType,
        duration=inquiry_in.duration,
        source=_inquiry_source(inquiry_in.source, source),
    )
    db.add(db_inquiry)
    db.commit()
    db.refresh(db_inquiry)
    return db_inquiry


def get_bookings(db: Session) -> List[models.TripBooking]:
    return db.query(models.TripBooking).options(joinedload(models.TripBooking.trip)).order_by(models.TripBooking.created_at.desc()).all()


def serialize_booking(booking: models.TripBooking) -> dict:
    return {
        "id": booking.id,
        "tripSlug": booking.trip.slug,
        "name": booking.full_name,
        "email": booking.email,
        "phone": booking.phone,
        "travelers": booking.travelers,
        "paymentMethod": booking.payment_method,
        "createdAt": booking.created_at,
    }


def get_inquiries(db: Session, contact_id: Optional[str] = None) -> List[models.TripInquiry]:
    q = db.query(models.TripInquiry)
    if contact_id:
        q = q.filter(models.TripInquiry.brevo_contact_id == contact_id)
    return q.order_by(models.TripInquiry.created_at.desc()).all()


def get_inquiry_by_id(db: Session, inquiry_id) -> Optional[models.TripInquiry]:
    return db.query(models.TripInquiry).filter(models.TripInquiry.id == inquiry_id).first()


def update_inquiry_status(db: Session, inquiry: models.TripInquiry, status: str) -> models.TripInquiry:
    inquiry.status = status
    db.commit()
    db.refresh(inquiry)
    return inquiry


def update_inquiry(db: Session, inquiry: models.TripInquiry, inquiry_in: schemas.InquiryUpdateSchema) -> models.TripInquiry:
    update_data = inquiry_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        if field == "firstName":
            inquiry.first_name = value
        elif field == "lastName":
            inquiry.last_name = value
        elif field == "groupSize":
            inquiry.group_size = value
        elif field == "inquiryType":
            inquiry.inquiry_type = value
        elif field == "subscribeNewsletter":
            inquiry.subscribe_newsletter = value
        else:
            setattr(inquiry, field, value)
    db.commit()
    db.refresh(inquiry)
    return inquiry


def delete_inquiry(db: Session, inquiry: models.TripInquiry) -> None:
    db.delete(inquiry)
    db.commit()


def serialize_inquiry(inquiry: models.TripInquiry) -> dict:
    return {
        "id": inquiry.id,
        "firstName": inquiry.first_name,
        "lastName": inquiry.last_name,
        "email": inquiry.email,
        "phone": inquiry.phone,
        "destination": inquiry.destination,
        "groupSize": inquiry.group_size,
        "inquiryType": inquiry.inquiry_type,
        "message": inquiry.message,
        "language": inquiry.language,
        "subscribeNewsletter": inquiry.subscribe_newsletter,
        "status": inquiry.status,
        "createdAt": inquiry.created_at,
        "interests": inquiry.interests,
        "country": inquiry.country,
        "favorite_destinations": inquiry.favorite_destinations,
        "city": inquiry.city,
        "preferredDate": inquiry.preferred_date.isoformat() if inquiry.preferred_date else None,
        "packageType": inquiry.package_type,
        "duration": inquiry.duration,
        "source": inquiry.source,
        "brevoContactId": inquiry.brevo_contact_id,
        "formFields": _inquiry_form_fields(inquiry.extra_fields),
    }


def _inquiry_form_fields(raw: Optional[str]) -> Optional[dict]:
    """Admin-added form answers kept in extra_fields as {"fields": {...}}."""
    import json

    try:
        extra = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None
    fields = extra.get("fields") if isinstance(extra, dict) else None
    return fields if isinstance(fields, dict) and fields else None


def get_newsletter_subscriptions(db: Session) -> List[models.NewsletterSubscription]:
    return db.query(models.NewsletterSubscription).order_by(models.NewsletterSubscription.created_at.desc()).all()


def serialize_newsletter_subscription(sub: models.NewsletterSubscription) -> dict:
    return {"id": sub.id, "email": sub.email, "createdAt": sub.created_at}


def get_newsletter_subscription(db: Session, email: str) -> Optional[models.NewsletterSubscription]:
    return db.query(models.NewsletterSubscription).filter(models.NewsletterSubscription.email == email).first()


def create_newsletter_subscription(db: Session, email: str) -> tuple[models.NewsletterSubscription, bool]:
    """Returns (subscription, created) — created is False for an already-subscribed
    email so callers can avoid re-sending a welcome email on every re-submit."""
    existing = get_newsletter_subscription(db, email)
    if existing:
        return existing, False
    db_sub = models.NewsletterSubscription(email=email)
    db.add(db_sub)
    db.commit()
    db.refresh(db_sub)
    return db_sub, True


def get_site_stats(db: Session) -> models.TripSiteStats:
    stats = db.query(models.TripSiteStats).first()
    if not stats:
        stats = models.TripSiteStats(countries_visited="50", clients_per_year="20,000")
        db.add(stats)
        db.commit()
        db.refresh(stats)
    return stats


def update_site_stats(db: Session, data: schemas.SiteStatsUpdateSchema) -> models.TripSiteStats:
    stats = get_site_stats(db)
    if data.countries_visited is not None:
        stats.countries_visited = data.countries_visited
    if data.clients_per_year is not None:
        stats.clients_per_year = data.clients_per_year
    db.commit()
    db.refresh(stats)
    return stats
