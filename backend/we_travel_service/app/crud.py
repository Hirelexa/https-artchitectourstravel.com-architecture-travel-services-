import json
import math
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from sqlalchemy import cast, func, text, String
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from typing import List, Optional
from . import models, schemas
from . import media_storage


def _section_media_urls(image_url, media_json) -> set:
    """All file URLs a CMS section currently points at (legacy image_url +
    the hero media_json ``items`` array), used to detect orphaned uploads."""
    urls = set()
    if image_url:
        urls.add(image_url)
    if media_json:
        try:
            parsed = json.loads(media_json)
            for u in parsed.get("items", []) or []:
                if isinstance(u, str) and u.strip():
                    urls.add(u.strip())
        except (ValueError, TypeError):
            pass
    return urls


# ════════════════════════════════════════
#  USER
# ════════════════════════════════════════
class UserCRUD:
    @staticmethod
    def get_by_email(db: Session, email: str) -> Optional[models.User]:
        # Unique 02/12: one account per email ignoring case / blanks
        # (uq_we_travel_users_email_ci). The exact match wins; "Ana@X.com"
        # then finds the account stored as "ana@x.com" (and vice versa), so
        # register / invite / public booking never try to insert a duplicate.
        if not email:
            return None
        exact = db.query(models.User).filter(models.User.email == email).first()
        if exact is not None:
            return exact
        key = email.strip().lower()
        if not key:
            return None
        return (
            db.query(models.User)
            .filter(func.lower(func.trim(models.User.email)) == key)
            .order_by(models.User.created_at.asc())
            .first()
        )

    @staticmethod
    def get_by_id(db: Session, user_id: str) -> Optional[models.User]:
        return db.query(models.User).filter(models.User.id == user_id).first()

    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.User]:
        return db.query(models.User).offset(skip).limit(limit).all()

    # cf261126 users (U2): the Users page lists Admin Portal accounts only
    # (Master User = admin, Staff User = staff / legacy manager), never the
    # customers, guides or suppliers created by bookings and the portals.
    STAFF_ROLE_MEMBERS = (models.UserRole.ADMIN, models.UserRole.MANAGER, models.UserRole.STAFF)

    @staticmethod
    def _staff_query(db: Session, search: Optional[str] = None):
        q = db.query(models.User).filter(models.User.role.in_(UserCRUD.STAFF_ROLE_MEMBERS))
        term = (search or "").strip()
        if term:
            like = f"%{term}%"
            q = q.filter(
                models.User.email.ilike(like)
                | models.User.full_name.ilike(like)
                | models.User.first_name.ilike(like)
                | models.User.last_name.ilike(like)
            )
        return q

    @staticmethod
    def get_staff(db: Session, skip: int = 0, limit: int = 50, search: Optional[str] = None) -> List[models.User]:
        return (
            UserCRUD._staff_query(db, search)
            .order_by(models.User.created_at.asc(), models.User.email.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    @staticmethod
    def count_staff(db: Session, search: Optional[str] = None) -> int:
        return UserCRUD._staff_query(db, search).count()

    @staticmethod
    def count_active_masters(db: Session, exclude_id: Optional[str] = None) -> int:
        q = db.query(models.User).filter(
            models.User.role == models.UserRole.ADMIN,
            models.User.is_active.is_(True),
        )
        if exclude_id:
            q = q.filter(models.User.id != exclude_id)
        return q.count()

    @staticmethod
    def create(db: Session, email: str, hashed_password: str, role: str = "customer", full_name: Optional[str] = None) -> models.User:
        user = models.User(email=email, hashed_password=hashed_password, role=role, full_name=full_name)
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def update(db: Session, user: models.User, data: dict) -> models.User:
        for k, v in data.items():
            setattr(user, k, v)
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def delete(db: Session, user: models.User):
        # 1. Nullify nullable FK relations
        db.query(models.ItineraryDoc).filter(models.ItineraryDoc.owner_id == user.id).update({models.ItineraryDoc.owner_id: None})
        db.query(models.LibraryBlock).filter(models.LibraryBlock.owner_id == user.id).update({models.LibraryBlock.owner_id: None})
        db.query(models.CRMTask).filter(models.CRMTask.assigned_to == user.id).update({models.CRMTask.assigned_to: None})
        db.query(models.TeamMember).filter(models.TeamMember.user_id == user.id).update({models.TeamMember.user_id: None})

        # 2. Delete child/dependent rows
        db.query(models.Session).filter(models.Session.user_id == user.id).delete()
        db.query(models.PasswordResetToken).filter(models.PasswordResetToken.user_id == user.id).delete()
        db.query(models.NotificationSettings).filter(models.NotificationSettings.user_id == user.id).delete()
        db.query(models.WidgetConfig).filter(models.WidgetConfig.user_id == user.id).delete()
        db.query(models.TrustVerification).filter(models.TrustVerification.user_id == user.id).delete()
        db.query(models.CRMEmailSettings).filter(models.CRMEmailSettings.user_id == user.id).delete()
        db.query(models.PaymentMethod).filter(models.PaymentMethod.user_id == user.id).delete()

        # AI Conversations & Messages
        conversation_ids = [c.id for c in db.query(models.AIConversation).filter(models.AIConversation.user_id == user.id).all()]
        db.query(models.AIMessage).filter(models.AIMessage.conversation_id.in_(conversation_ids)).delete(synchronize_session=False)
        db.query(models.AIConversation).filter(models.AIConversation.user_id == user.id).delete()

        db.query(models.TripReview).filter(models.TripReview.reviewer_id == user.id).delete()
        db.query(models.Reference).filter((models.Reference.from_user_id == user.id) | (models.Reference.to_user_id == user.id)).delete()
        db.query(models.PartnerHub).filter(models.PartnerHub.user_id == user.id).delete()
        db.query(models.TeamMember).filter(models.TeamMember.owner_id == user.id).delete()

        # Marketplace Posts & Connection Requests
        post_ids = [p.id for p in db.query(models.MarketplacePost).filter(models.MarketplacePost.user_id == user.id).all()]
        db.query(models.ConnectionRequest).filter(models.ConnectionRequest.post_id.in_(post_ids)).delete(synchronize_session=False)
        db.query(models.MarketplacePost).filter(models.MarketplacePost.user_id == user.id).delete()
        db.query(models.ConnectionRequest).filter((models.ConnectionRequest.from_user_id == user.id) | (models.ConnectionRequest.to_user_id == user.id)).delete()

        # Bookings & Invoices & Payments & Participants
        booking_ids = [b.id for b in db.query(models.Booking).filter(models.Booking.customer_id == user.id).all()]
        db.query(models.BookingParticipant).filter(models.BookingParticipant.booking_id.in_(booking_ids)).delete(synchronize_session=False)
        db.query(models.Payment).filter(models.Payment.booking_id.in_(booking_ids)).delete(synchronize_session=False)
        db.query(models.Invoice).filter(models.Invoice.booking_id.in_(booking_ids)).delete(synchronize_session=False)
        db.query(models.Booking).filter(models.Booking.customer_id == user.id).delete()

        db.query(models.Note).filter(models.Note.created_by == user.id).delete()

        # Guides & Assignments & Tours Nullification
        guide_ids = [g.id for g in db.query(models.Guide).filter(models.Guide.user_id == user.id).all()]
        db.query(models.Tour).filter(models.Tour.guide_id.in_(guide_ids)).update({models.Tour.guide_id: None}, synchronize_session=False)
        db.query(models.GuideAssignment).filter(models.GuideAssignment.guide_id.in_(guide_ids)).delete(synchronize_session=False)
        db.query(models.Guide).filter(models.Guide.user_id == user.id).delete()

        db.query(models.BlogPost).filter(models.BlogPost.author_id == user.id).delete()

        # 3. Delete user
        db.delete(user)
        db.commit()


# ════════════════════════════════════════
#  SESSION
# ════════════════════════════════════════
class SessionCRUD:
    @staticmethod
    def create(db: Session, user_id: str, refresh_token: str, expires_at) -> models.Session:
        session = models.Session(user_id=user_id, refresh_token=refresh_token, expires_at=expires_at)
        db.add(session)
        db.commit()
        db.refresh(session)
        return session

    @staticmethod
    def get_by_token(db: Session, refresh_token: str) -> Optional[models.Session]:
        return db.query(models.Session).filter(models.Session.refresh_token == refresh_token).first()

    @staticmethod
    def delete(db: Session, refresh_token: str):
        db.query(models.Session).filter(models.Session.refresh_token == refresh_token).delete()
        db.commit()


# ════════════════════════════════════════
#  CONTACT
# ════════════════════════════════════════
class ContactCRUD:
    @staticmethod
    def _booking_stats(db: Session, contact: models.Contact) -> dict:
        """Compute trips_count, total_booked, last_booked_at by matching contact email to user."""
        user = db.query(models.User).filter(models.User.email == contact.email).first()
        if not user:
            return {"trips_count": 0, "total_booked": 0.0, "last_booked_at": None}
        bookings = db.query(models.Booking).filter(models.Booking.customer_id == user.id).all()
        trips_count = len(bookings)
        total_booked = sum(b.total_price for b in bookings)
        last_booked_at = max((b.created_at for b in bookings), default=None)
        return {"trips_count": trips_count, "total_booked": total_booked, "last_booked_at": last_booked_at}

    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.Contact]:
        return db.query(models.Contact).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, contact_id: str) -> Optional[models.Contact]:
        return db.query(models.Contact).filter(models.Contact.id == contact_id).first()

    @staticmethod
    def get_by_crm_contact_id(db: Session, crm_contact_id: str) -> Optional[models.Contact]:
        return db.query(models.Contact).filter(models.Contact.crm_contact_id == crm_contact_id).first()

    @staticmethod
    def _email_taken(db: Session, exc: IntegrityError, email: Optional[str]):
        """409 for the uq_we_travel_contacts_email_ci race (two creates of
        the same email at once); any other integrity error is re-raised."""
        from fastapi import HTTPException
        from .unique_constraints_021226 import violated_constraint

        if violated_constraint(exc) == "uq_we_travel_contacts_email_ci":
            return HTTPException(status_code=409, detail=f"A contact with the email {email} already exists")
        return None

    @staticmethod
    def create(db: Session, contact: schemas.ContactCreate) -> models.Contact:
        db_contact = models.Contact(**contact.model_dump())
        db.add(db_contact)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            conflict = ContactCRUD._email_taken(db, exc, db_contact.email)
            if conflict is not None:
                raise conflict
            raise
        db.refresh(db_contact)
        return db_contact

    @staticmethod
    def update(db: Session, contact: models.Contact, data: dict) -> models.Contact:
        for k, v in data.items():
            setattr(contact, k, v)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            conflict = ContactCRUD._email_taken(db, exc, data.get("email"))
            if conflict is not None:
                raise conflict
            raise
        db.refresh(contact)
        return contact

    @staticmethod
    def delete(db: Session, contact: models.Contact):
        # Cascadingly delete children to avoid foreign key constraint issues
        for note in list(contact.notes):
            db.delete(note)
        for task in list(contact.crm_tasks):
            db.delete(task)
        for log in list(contact.activity_logs):
            db.delete(log)
        for opp in list(contact.opportunities):
            db.delete(opp)
        db.delete(contact)
        db.commit()


# ════════════════════════════════════════
#  PIPELINE STAGE
# ════════════════════════════════════════
class PipelineStageCRUD:
    @staticmethod
    def get_all(db: Session) -> List[models.PipelineStage]:
        return db.query(models.PipelineStage).order_by(models.PipelineStage.order_index).all()

    @staticmethod
    def create(db: Session, stage: schemas.PipelineStageCreate) -> models.PipelineStage:
        db_stage = models.PipelineStage(**stage.model_dump(exclude_none=True))
        db.add(db_stage)
        db.commit()
        db.refresh(db_stage)
        return db_stage


# ════════════════════════════════════════
#  OPPORTUNITY
# ════════════════════════════════════════
class OpportunityCRUD:
    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.Opportunity]:
        return db.query(models.Opportunity).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, opp_id: str) -> Optional[models.Opportunity]:
        return db.query(models.Opportunity).filter(models.Opportunity.id == opp_id).first()

    @staticmethod
    def create(db: Session, opp: schemas.OpportunityCreate) -> models.Opportunity:
        fields = {"title", "contact_id", "stage_id", "source", "value", "assigned_to"}
        db_opp = models.Opportunity(**{k: v for k, v in opp.model_dump().items() if k in fields})
        db.add(db_opp)
        db.commit()
        db.refresh(db_opp)
        return db_opp

    @staticmethod
    def update(db: Session, opp: models.Opportunity, data: dict) -> models.Opportunity:
        for k, v in data.items():
            setattr(opp, k, v)
        db.commit()
        db.refresh(opp)
        return opp

    @staticmethod
    def delete(db: Session, opp: models.Opportunity):
        # Notes / tasks / activity / emails stay on the contact (platform tests 25/11 §3.1).
        for model in (models.Note, models.CRMTask, models.ActivityLog, models.CRMEmailMessage):
            db.query(model).filter(model.opportunity_id == opp.id).update({"opportunity_id": None}, synchronize_session=False)
        db.delete(opp)
        db.commit()


# ════════════════════════════════════════
#  OPPORTUNITY TRIP (junction)
# ════════════════════════════════════════
class OpportunityTripCRUD:
    @staticmethod
    def list(db: Session, opp_id: str) -> List[models.OpportunityTrip]:
        return db.query(models.OpportunityTrip).filter(
            models.OpportunityTrip.opportunity_id == opp_id
        ).all()

    @staticmethod
    def add(db: Session, opp_id: str, trip_id: str) -> models.OpportunityTrip:
        existing = db.query(models.OpportunityTrip).filter(
            models.OpportunityTrip.opportunity_id == opp_id,
            models.OpportunityTrip.trip_id == trip_id
        ).first()
        if existing:
            return existing
        ot = models.OpportunityTrip(opportunity_id=opp_id, trip_id=trip_id)
        db.add(ot)
        db.commit()
        db.refresh(ot)
        return ot

    @staticmethod
    def remove(db: Session, opp_id: str, trip_id: str):
        db.query(models.OpportunityTrip).filter(
            models.OpportunityTrip.opportunity_id == opp_id,
            models.OpportunityTrip.trip_id == trip_id
        ).delete()
        db.commit()

    @staticmethod
    def list_by_trip(db: Session, trip_id: str) -> List[models.OpportunityTrip]:
        return db.query(models.OpportunityTrip).filter(
            models.OpportunityTrip.trip_id == trip_id
        ).all()


# ════════════════════════════════════════
#  NOTE
# ════════════════════════════════════════
class NoteCRUD:
    @staticmethod
    def get_by_contact(db: Session, contact_id: str) -> List[models.Note]:
        return db.query(models.Note).filter(models.Note.contact_id == contact_id).all()

    @staticmethod
    def create(db: Session, contact_id: str, body: str, created_by: str) -> models.Note:
        note = models.Note(contact_id=contact_id, body=body, created_by=created_by)
        db.add(note)
        db.commit()
        db.refresh(note)
        return note


# ════════════════════════════════════════
#  CRM TASK
# ════════════════════════════════════════
class CRMTaskCRUD:
    @staticmethod
    def get_by_contact(db: Session, contact_id: str) -> List[models.CRMTask]:
        return db.query(models.CRMTask).filter(models.CRMTask.contact_id == contact_id).all()

    @staticmethod
    def create(db: Session, contact_id: str, data: dict) -> models.CRMTask:
        task = models.CRMTask(contact_id=contact_id, **data)
        db.add(task)
        db.commit()
        db.refresh(task)
        return task


# ════════════════════════════════════════
#  ACTIVITY LOG
# ════════════════════════════════════════
class ActivityLogCRUD:
    @staticmethod
    def get_by_contact(db: Session, contact_id: str) -> List[models.ActivityLog]:
        return (
            db.query(models.ActivityLog)
            .filter(models.ActivityLog.contact_id == contact_id)
            .order_by(models.ActivityLog.created_at.desc())
            .all()
        )

    @staticmethod
    def create(db: Session, contact_id: str, type: str, description: str,
               opportunity_id: Optional[str] = None, user_id: Optional[str] = None) -> models.ActivityLog:
        log = models.ActivityLog(contact_id=contact_id, type=type, description=description,
                                 opportunity_id=opportunity_id, user_id=user_id)
        db.add(log)
        db.commit()
        db.refresh(log)
        return log


# ════════════════════════════════════════
#  DESTINATION
# ════════════════════════════════════════
def _geocode_destination(name: Optional[str], country: Optional[str]) -> Optional[tuple]:
    """Best-effort live geocode via OpenStreetMap Nominatim. Returns (lat, lng) or
    None on any failure/no-match — callers must never fabricate a coordinate."""
    query = ", ".join(p for p in (name, country) if p)
    if not query:
        return None
    try:
        import httpx
        resp = httpx.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": query, "format": "json", "limit": 1},
            headers={"User-Agent": "artchitectours-we-travel-service/1.0"},
            timeout=8.0,
        )
        resp.raise_for_status()
        results = resp.json()
        if results:
            return float(results[0]["lat"]), float(results[0]["lon"])
    except Exception as geo_err:
        print(f"[Warning] Destination geocode failed for '{query}': {geo_err}")
    return None


class DestinationCRUD:
    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.Destination]:
        return db.query(models.Destination).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, dest_id: str) -> Optional[models.Destination]:
        return db.query(models.Destination).filter(models.Destination.id == dest_id).first()

    @staticmethod
    def create(db: Session, data: dict) -> models.Destination:
        if data.get("latitude") is None or data.get("longitude") is None:
            coords = _geocode_destination(data.get("name"), data.get("country"))
            if coords:
                data = {**data, "latitude": coords[0], "longitude": coords[1]}
        dest = models.Destination(**data)
        db.add(dest)
        db.commit()
        db.refresh(dest)
        return dest

    @staticmethod
    def update(db: Session, dest: models.Destination, data: dict) -> models.Destination:
        for k, v in data.items():
            setattr(dest, k, v)
        if ("name" in data or "country" in data) and "latitude" not in data and "longitude" not in data:
            coords = _geocode_destination(dest.name, dest.country)
            if coords:
                dest.latitude, dest.longitude = coords
        db.commit()
        db.refresh(dest)
        return dest

    @staticmethod
    def delete(db: Session, dest: models.Destination):
        db.delete(dest)
        db.commit()


class SiteStatsCRUD:
    """Single-row settings table — there is exactly one SiteStats record, created
    on first read/write, holding the manually-entered marketing numbers shown on
    the public trips site."""

    @staticmethod
    def get(db: Session) -> models.SiteStats:
        stats = db.query(models.SiteStats).first()
        if not stats:
            stats = models.SiteStats()
            db.add(stats)
            db.commit()
            db.refresh(stats)
        return stats

    @staticmethod
    def update(db: Session, data: dict) -> models.SiteStats:
        stats = SiteStatsCRUD.get(db)
        for k, v in data.items():
            setattr(stats, k, v)
        db.commit()
        db.refresh(stats)
        return stats


# ════════════════════════════════════════
#  SITE REVIEWS (public trips-site Reviews section)
# ════════════════════════════════════════
class SiteReviewCRUD:
    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 200, include_inactive: bool = True) -> List[models.SiteReview]:
        q = db.query(models.SiteReview)
        if not include_inactive:
            q = q.filter((models.SiteReview.is_active.is_(None)) | (models.SiteReview.is_active.is_(True)))
        return (
            q.order_by(
                func.coalesce(models.SiteReview.sort_order, 0).asc(),
                models.SiteReview.created_at.desc(),
            )
            .offset(skip)
            .limit(limit)
            .all()
        )

    @staticmethod
    def next_sort_order(db: Session) -> int:
        current = db.query(func.max(models.SiteReview.sort_order)).scalar()
        return int(current or 0) + 1

    @staticmethod
    def reorder(db: Session, ids: list) -> None:
        for position, review_id in enumerate(ids, start=1):
            db.query(models.SiteReview).filter(models.SiteReview.id == review_id).update(
                {models.SiteReview.sort_order: position}, synchronize_session=False
            )
        db.commit()

    @staticmethod
    def get_by_id(db: Session, review_id: str) -> Optional[models.SiteReview]:
        return db.query(models.SiteReview).filter(models.SiteReview.id == review_id).first()

    @staticmethod
    def create(db: Session, data: dict) -> models.SiteReview:
        review = models.SiteReview(**data)
        db.add(review)
        db.commit()
        db.refresh(review)
        return review

    @staticmethod
    def update(db: Session, review: models.SiteReview, data: dict) -> models.SiteReview:
        for k, v in data.items():
            setattr(review, k, v)
        db.commit()
        db.refresh(review)
        return review

    @staticmethod
    def delete(db: Session, review: models.SiteReview):
        db.delete(review)
        db.commit()


_cms_schema_checked = False

def ensure_cms_schema(db: Session):
    global _cms_schema_checked
    if _cms_schema_checked:
        return
    try:
        db.execute(text("ALTER TABLE we_travel.cms_sections ADD COLUMN IF NOT EXISTS media_json TEXT"))
        db.commit()
        _cms_schema_checked = True
    except Exception:
        db.rollback()


# CMS translation rows are keyed by a 3-letter language code ("ENG"/"ESP"/"FRA"...).
# The admin portal sends those codes, but the public trip sites send 2-letter
# codes ("en"/"es"/"fr") from getSiteLang(). Without normalising, an admin edit
# saved under "ESP" is never found for a "?lang=es" request (it becomes "ES"),
# so the site keeps showing an auto-translated fallback instead of the edit.
_CMS_LANG_ALIASES = {
    "EN": "ENG", "ENG": "ENG", "ENGLISH": "ENG",
    "ES": "ESP", "ESP": "ESP", "SPA": "ESP", "SPANISH": "ESP", "ESPANOL": "ESP",
    "FR": "FRA", "FRA": "FRA", "FRE": "FRA", "FRENCH": "FRA", "FRANCAIS": "FRA",
    "PT": "PORT", "PT-BR": "PORT", "PORT": "PORT", "POR": "PORT", "PORTUGUESE": "PORT",
    "CA": "CAT", "CAT": "CAT", "CATALAN": "CAT",
    "DE": "DEU", "DEU": "DEU", "GER": "DEU", "GERMAN": "DEU",
    "IT": "ITA", "ITA": "ITA", "ITALIAN": "ITA",
}


def normalize_cms_lang(lang: Optional[str]) -> str:
    """Map any language spelling (en/eng/english, es/esp/spanish, ...) to the
    canonical 3-letter CMS code. Unknown values fall back to ENG."""
    if not lang:
        return "ENG"
    key = str(lang).strip().upper().replace("_", "-")
    return _CMS_LANG_ALIASES.get(key, key if len(key) == 3 else "ENG")


class CmsPageCRUD:
    @staticmethod
    def get_all(db: Session, published_only: bool = False) -> List[models.CmsPage]:
        ensure_cms_schema(db)
        q = db.query(models.CmsPage)
        if published_only:
            q = q.filter(models.CmsPage.is_published == True)  # noqa: E712
        return q.order_by(models.CmsPage.slug).all()

    @staticmethod
    def get_by_slug(db: Session, slug: str) -> Optional[models.CmsPage]:
        ensure_cms_schema(db)
        return db.query(models.CmsPage).filter(models.CmsPage.slug == slug).first()

    @staticmethod
    def get_or_create(db: Session, slug: str, title: Optional[str] = None) -> models.CmsPage:
        ensure_cms_schema(db)
        page = CmsPageCRUD.get_by_slug(db, slug)
        if page:
            return page
        page = models.CmsPage(slug=slug, title=title)
        db.add(page)
        db.commit()
        db.refresh(page)
        return page

    @staticmethod
    def create(db: Session, data: dict) -> models.CmsPage:
        ensure_cms_schema(db)
        slug = (data.get("slug") or "").strip().strip("/").lower()
        if not slug:
            raise ValueError("Page slug cannot be empty")
        existing = CmsPageCRUD.get_by_slug(db, slug)
        if existing:
            raise ValueError(f"Page with slug '{slug}' already exists")
        title = data.get("title")
        is_published = data.get("is_published", True)
        page = models.CmsPage(slug=slug, title=title, is_published=is_published)
        db.add(page)
        db.commit()
        # A page now lives at /pages/{slug}: an old redirect from that path
        # would hide it (client feedback 05/12 C4).
        from . import url_redirects
        if slug not in url_redirects.NON_PAGE_CMS_SLUGS:
            url_redirects.safe_drop_redirect(db, url_redirects.page_path(slug))
        db.refresh(page)
        return page

    @staticmethod
    def update(db: Session, page: models.CmsPage, data: dict) -> models.CmsPage:
        ensure_cms_schema(db)
        old_slug = page.slug
        if "slug" in data and data["slug"]:
            new_slug = data["slug"].strip().strip("/").lower()
            if new_slug != page.slug:
                existing = CmsPageCRUD.get_by_slug(db, new_slug)
                if existing and existing.id != page.id:
                    raise ValueError(f"Page with slug '{new_slug}' already exists")
                page.slug = new_slug
        if "title" in data:
            page.title = data["title"]
        if "is_published" in data:
            page.is_published = data["is_published"]
        db.commit()
        new_slug = page.slug
        # Slug change: /pages/{old} keeps working through a 301 to the new URL
        # (client feedback 05/12 C4). Never breaks the save (logged instead).
        if old_slug and new_slug != old_slug:
            from . import url_redirects
            if old_slug not in url_redirects.NON_PAGE_CMS_SLUGS:
                url_redirects.safe_record_redirect(
                    db, url_redirects.page_path(old_slug), url_redirects.page_path(new_slug)
                )
        db.refresh(page)
        return page

    @staticmethod
    def delete(db: Session, page: models.CmsPage):
        ensure_cms_schema(db)
        db.delete(page)
        db.commit()

    @staticmethod
    def upsert_section(db: Session, page: models.CmsPage, section_key: str, data: dict, lang: str = "ENG") -> models.CmsSection:
        ensure_cms_schema(db)
        lang_code = normalize_cms_lang(lang)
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

        # Snapshot the media URLs before we overwrite them so we can delete any
        # file that is no longer referenced (admin swapping a hero image/video).
        media_json_curr = getattr(section, "media_json", None)
        old_media_urls = _section_media_urls(section.image_url, media_json_curr)

        if "image_url" in data and lang_code == "ENG":
            section.image_url = data["image_url"]
        # media_json is language-independent structured media config — always
        # store it on the section row regardless of the editing language.
        if "media_json" in data:
            if hasattr(section, "media_json"):
                section.media_json = data["media_json"]
        if "sort_order" in data:
            section.sort_order = data["sort_order"]
        if not getattr(section, "updated_at", None):
            section.updated_at = datetime.utcnow()
        db.commit()

        # Orphan cleanup: only meaningful when this call actually touched media.
        if "image_url" in data or "media_json" in data:
            try:
                new_media_urls = _section_media_urls(section.image_url, getattr(section, "media_json", None))
                for stale in old_media_urls - new_media_urls:
                    media_storage.delete_by_url(stale)
            except Exception:
                pass
        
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
        if lang_code == "ENG":
            try:
                # JSON bodies: only label/title values are translated, URLs never
                # (client feedback 05/12 C3).
                from .cms_json_translation import translate_cms_body, translate_cms_text
                for other_lang in ["ESP", "FRA"]:
                    other_trans = db.query(models.CmsSectionTranslation).filter_by(section_id=section.id, language=other_lang).first()
                    if not other_trans:
                        other_trans = models.CmsSectionTranslation(section_id=section.id, language=other_lang)
                        db.add(other_trans)
                    if "title" in data:
                        other_trans.title = translate_cms_text(data["title"], other_lang)
                    if "subtitle" in data:
                        other_trans.subtitle = translate_cms_text(data["subtitle"], other_lang)
                    if "body" in data:
                        other_trans.body = translate_cms_body(data["body"], other_lang)
                    if "image_url" in data:
                        other_trans.image_url = data["image_url"]
                db.commit()
            except Exception:
                db.rollback()
            
        return section

    @staticmethod
    def get_or_create_section(db: Session, page: models.CmsPage, section_key: str) -> models.CmsSection:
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


class CmsSectionItemCRUD:
    @staticmethod
    def get_by_id(db: Session, item_id: str) -> Optional[models.CmsSectionItem]:
        return db.query(models.CmsSectionItem).filter(models.CmsSectionItem.id == item_id).first()

    @staticmethod
    def create(db: Session, section_id: str, data: dict, lang: str = "ENG") -> models.CmsSectionItem:
        lang_code = normalize_cms_lang(lang)
        if data.get("sort_order") is None:
            max_order = (
                db.query(models.CmsSectionItem)
                .filter(models.CmsSectionItem.section_id == section_id)
                .count()
            )
            data = {**data, "sort_order": max_order}
            
        # The item's link / image are language-independent (parent columns): an
        # item created from the ES/FR editor used to keep them NULL, so it had
        # no link in English (client feedback 05/12 C3).
        parent_data = {
            "section_id": section_id,
            "image_url": data.get("image_url"),
            "link_url": data.get("link_url"),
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
            
            # Pre-translate to other languages. JSON bodies (e.g. the Trips menu
            # sub-items) translate only their label/title values; URLs are
            # copied unchanged (client feedback 05/12 C3).
            from .cms_json_translation import translate_cms_body, translate_cms_text
            for other_lang in ["ESP", "FRA"]:
                other_trans = models.CmsSectionItemTranslation(
                    item_id=item.id,
                    language=other_lang,
                    title=translate_cms_text(data.get("title", ""), other_lang),
                    subtitle=translate_cms_text(data.get("subtitle", ""), other_lang),
                    body=translate_cms_body(data.get("body", ""), other_lang),
                    image_url=data.get("image_url"),
                    link_url=data.get("link_url")
                )
                db.add(other_trans)
                
        db.commit()
        db.refresh(item)
        return item

    @staticmethod
    def update(db: Session, item: models.CmsSectionItem, data: dict, lang: str = "ENG") -> models.CmsSectionItem:
        lang_code = normalize_cms_lang(lang)
        # English texts before this save: ES/FR texts whose English source did
        # not change are kept (client feedback 05/12 C3).
        old_eng = {}
        if lang_code == "ENG":
            eng_before = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language="ENG").first()
            for key in ("title", "subtitle", "body"):
                value = getattr(eng_before, key) if eng_before is not None else None
                old_eng[key] = value if value is not None else getattr(item, key)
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
        
        # Pre-translate to other languages if ENG is updated. A text whose
        # English source is unchanged keeps its ES/FR version; a JSON body (Trips
        # menu sub-items) is rebuilt from the English structure, label by label,
        # URLs copied unchanged (client feedback 05/12 C3).
        if lang_code == "ENG":
            from .cms_json_translation import rebuild_translated_body, retranslate_text
            for other_lang in ["ESP", "FRA"]:
                other_trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language=other_lang).first()
                if not other_trans:
                    other_trans = models.CmsSectionItemTranslation(item_id=item.id, language=other_lang)
                    db.add(other_trans)
                if "title" in data:
                    other_trans.title = retranslate_text(data["title"], old_eng.get("title"), other_trans.title, other_lang)
                if "subtitle" in data:
                    other_trans.subtitle = retranslate_text(data["subtitle"], old_eng.get("subtitle"), other_trans.subtitle, other_lang)
                if "body" in data:
                    other_trans.body = rebuild_translated_body(data["body"], old_eng.get("body"), other_trans.body, other_lang)
                if "image_url" in data:
                    other_trans.image_url = data["image_url"]
                if "link_url" in data:
                    other_trans.link_url = data["link_url"]
            db.commit()
            
        db.refresh(item)
        return item

    @staticmethod
    def delete(db: Session, item: models.CmsSectionItem):
        db.delete(item)
        db.commit()


class CmsFormCRUD:
    @staticmethod
    def get_all(db: Session) -> List[models.CmsForm]:
        return db.query(models.CmsForm).order_by(models.CmsForm.form_key).all()

    @staticmethod
    def get_by_key(db: Session, form_key: str) -> Optional[models.CmsForm]:
        return db.query(models.CmsForm).filter(models.CmsForm.form_key == form_key).first()

    @staticmethod
    def get_or_create(db: Session, form_key: str, title: Optional[str] = None) -> models.CmsForm:
        form = CmsFormCRUD.get_by_key(db, form_key)
        if form:
            return form
        form = models.CmsForm(form_key=form_key, title=title)
        db.add(form)
        db.commit()
        db.refresh(form)
        return form

    @staticmethod
    def get_field(db: Session, field_id: str) -> Optional[models.CmsFormField]:
        return db.query(models.CmsFormField).filter(models.CmsFormField.id == field_id).first()

    @staticmethod
    def create_field(db: Session, form: models.CmsForm, data: dict) -> models.CmsFormField:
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

    @staticmethod
    def update_field(db: Session, field: models.CmsFormField, data: dict) -> models.CmsFormField:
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

    @staticmethod
    def delete_field(db: Session, field: models.CmsFormField):
        db.delete(field)
        db.commit()


# ════════════════════════════════════════
#  RESOURCES (Inventory)
# ════════════════════════════════════════
class ResourceCRUD:
    @staticmethod
    def get_all(db: Session, trip_id: Optional[str] = None, skip: int = 0, limit: int = 200) -> List[models.Resource]:
        query = db.query(models.Resource)
        if trip_id:
            query = query.filter(models.Resource.trip_id == trip_id)
        return query.order_by(models.Resource.created_at.desc()).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, resource_id: str) -> Optional[models.Resource]:
        return db.query(models.Resource).filter(models.Resource.id == resource_id).first()

    @staticmethod
    def create(db: Session, data: dict) -> models.Resource:
        resource = models.Resource(**data)
        db.add(resource)
        db.commit()
        db.refresh(resource)
        return resource

    @staticmethod
    def update(db: Session, resource: models.Resource, data: dict) -> models.Resource:
        for k, v in data.items():
            setattr(resource, k, v)
        db.commit()
        db.refresh(resource)
        return resource

    @staticmethod
    def delete(db: Session, resource: models.Resource):
        db.delete(resource)
        db.commit()


# ════════════════════════════════════════
#  TRIP
# ════════════════════════════════════════
def _is_unique_violation(exc: BaseException) -> bool:
    """True for a UNIQUE violation (PostgreSQL 23505, or SQLite in tests);
    other integrity errors (NOT NULL, FK) must not be reported as "already used"."""
    orig = getattr(exc, "orig", None)
    if getattr(orig, "pgcode", None) == "23505":
        return True
    return "unique" in str(orig or exc).lower()


class TripCRUD:
    @staticmethod
    def _complete_if_past(db: Session, trip: models.Trip) -> models.Trip:
        if (
            trip.end_date
            and trip.status in (models.TripStatus.UPCOMING, models.TripStatus.ACTIVE)
            and trip.end_date.replace(tzinfo=trip.end_date.tzinfo or timezone.utc) < datetime.now(timezone.utc)
        ):
            trip.status = models.TripStatus.PAST
            try:
                db.commit()
                db.refresh(trip)
            except Exception:
                db.rollback()
        return trip

    @staticmethod
    def with_trip_type(trip: models.Trip) -> models.Trip:
        """Attach ``trip_type`` (catalogue / open / past, the same rule as the
        public site — trip_type_of) for TripResponse (platform tests 25/11 #1.1)."""
        if trip is not None:
            try:
                trip.trip_type = trip_type_of(trip)
            except Exception:  # noqa: BLE001 — never break the admin list over it
                trip.trip_type = None
        return trip

    # ── Trip ID (trip_ref), platform tests 25/11 #1.4 ─────────────────────────
    # Free text typed by the admin (any characters, accents, spaces, length),
    # trimmed, unique (case-insensitive). Empty on create → generated.
    @staticmethod
    def trip_ref_owner(db: Session, ref: str, exclude_id: Optional[str] = None) -> Optional[models.Trip]:
        # Same key as the unique index uq_we_travel_trips_trip_ref_ci (02/12):
        # lower(btrim(trip_ref)), so the 409 check and the database agree.
        q = db.query(models.Trip).filter(func.lower(func.trim(models.Trip.trip_ref)) == ref.strip().lower())
        if exclude_id:
            q = q.filter(models.Trip.id != exclude_id)
        return q.first()

    @staticmethod
    def trip_ref_taken_error(ref: str, owner: Optional[models.Trip]):
        from fastapi import HTTPException
        title = (owner.title if owner is not None else None) or "another trip"
        return HTTPException(status_code=409, detail=f"Trip ID '{ref}' is already used by trip '{title}'.")

    @staticmethod
    def generate_trip_ref(db: Session) -> str:
        """Next "TRIP 000123" from the sequence, skipping values already taken
        (e.g. typed by hand)."""
        for _ in range(200):
            try:
                seq_val = db.execute(text("SELECT nextval('we_travel.trip_ref_seq')")).scalar()
                ref = f"TRIP {seq_val:06d}"
            except Exception:
                db.rollback()
                ref = f"TRIP {uuid.uuid4().hex[:6].upper()}"
            if not TripCRUD.trip_ref_owner(db, ref):
                return ref
        return f"TRIP {uuid.uuid4().hex[:8].upper()}"

    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.Trip]:
        trips = (
            db.query(models.Trip)
            .options(selectinload(models.Trip.packages), selectinload(models.Trip.tasks), selectinload(models.Trip.tours))
            .order_by(models.Trip.created_at.desc().nullslast())
            .offset(skip)
            .limit(limit)
            .all()
        )
        now_utc = datetime.now(timezone.utc)
        dirty = False
        for trip in trips:
            if (
                trip.end_date
                and trip.status in (models.TripStatus.UPCOMING, models.TripStatus.ACTIVE)
                and trip.end_date.replace(tzinfo=trip.end_date.tzinfo or timezone.utc) < now_utc
            ):
                trip.status = models.TripStatus.PAST
                dirty = True
        if dirty:
            try:
                db.commit()
            except Exception:
                db.rollback()
        return trips

    @staticmethod
    def get_by_id(db: Session, trip_id: str) -> Optional[models.Trip]:
        trip = (
            db.query(models.Trip)
            .options(selectinload(models.Trip.packages), selectinload(models.Trip.tasks))
            .filter(models.Trip.id == trip_id)
            .first()
        )
        if trip:
            trip = TripCRUD._complete_if_past(db, trip)
        return trip

    @staticmethod
    def create(db: Session, trip: schemas.TripCreate) -> models.Trip:
        data = trip.model_dump()
        if data.get("status"):
            val = data["status"]
            if hasattr(val, "value"):
                val = val.value
            if isinstance(val, str):
                data["status"] = val.upper()
        dest_id = data.get("destination_id")
        if dest_id:
            dest_exists = db.query(models.Destination.id).filter(models.Destination.id == dest_id).first()
            if not dest_exists:
                data["destination_id"] = None
        # Trip ID typed in the wizard wins; empty → generated (platform tests 25/11 #1.4).
        ref = str(data.get("trip_ref") or "").strip()
        if ref:
            owner = TripCRUD.trip_ref_owner(db, ref)
            if owner is not None:
                raise TripCRUD.trip_ref_taken_error(ref, owner)
            data["trip_ref"] = ref
        else:
            data["trip_ref"] = TripCRUD.generate_trip_ref(db)
        db_trip = models.Trip(**data)
        db.add(db_trip)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            if not _is_unique_violation(exc):
                raise  # e.g. a missing required value: not a "Trip ID / URL taken" case
            owner = TripCRUD.trip_ref_owner(db, data["trip_ref"])
            if owner is not None:
                raise TripCRUD.trip_ref_taken_error(data["trip_ref"], owner)
            # Unique slug (model: unique=True; index ensured 02/12) — never a bare 500.
            from fastapi import HTTPException
            raise HTTPException(status_code=409, detail="This trip could not be saved: a unique value (Trip ID or URL) is already used by another trip.")
        db.refresh(db_trip)
        return db_trip

    @staticmethod
    def update(db: Session, trip: models.Trip, data: dict) -> models.Trip:
        # Trip ID edits (platform tests 25/11 #1.4): trimmed, unique → 409. An
        # empty value keeps the current ID (a trip always has one). The old
        # `new_id` primary-key rewrite was removed: nothing used it, and changing
        # trips.id would orphan bookings/tours/opportunities.
        data.pop("new_id", None)
        if "trip_ref" in data:
            ref = str(data.get("trip_ref") or "").strip()
            if not ref or ref == (trip.trip_ref or ""):
                data.pop("trip_ref")
            else:
                owner = TripCRUD.trip_ref_owner(db, ref, exclude_id=trip.id)
                if owner is not None:
                    raise TripCRUD.trip_ref_taken_error(ref, owner)
                data["trip_ref"] = ref

        if "destination_id" in data and data["destination_id"]:
            dest_exists = db.query(models.Destination.id).filter(models.Destination.id == data["destination_id"]).first()
            if not dest_exists:
                data["destination_id"] = None

        for k, v in data.items():
            if k == "status" and v:
                val = v.value if hasattr(v, "value") else v
                if isinstance(val, str):
                    v = val.upper()
            if hasattr(trip, k):
                setattr(trip, k, v)
        try:
            db.commit()
        except IntegrityError as exc:
            # Unique trip_ref / slug race — never a bare 500 (platform tests 25/11 #1.4).
            db.rollback()
            if not _is_unique_violation(exc):
                raise
            ref = data.get("trip_ref")
            from fastapi import HTTPException
            if ref:
                raise TripCRUD.trip_ref_taken_error(ref, TripCRUD.trip_ref_owner(db, ref, exclude_id=trip.id))
            raise HTTPException(status_code=409, detail="This trip could not be saved: a unique value (Trip ID or URL) is already used by another trip.")
        db.refresh(trip)
        return trip

    @staticmethod
    def delete(db: Session, trip: models.Trip):
        # These reference trips.id with ON DELETE NO ACTION and aren't covered by an
        # ORM cascade on Trip, so they must be cleared manually or the FK blocks the delete.
        db.query(models.TripPublishNotification).filter(models.TripPublishNotification.trip_id == trip.id).delete()
        db.query(models.TripReview).filter(models.TripReview.trip_id == trip.id).delete()
        db.query(models.Resource).filter(models.Resource.trip_id == trip.id).delete()
        db.query(models.TripTranslation).filter(models.TripTranslation.trip_id == trip.id).delete()

        tour_ids = [
            row[0] for row in
            db.query(models.Tour.id).filter(models.Tour.trip_id == trip.id).all()
        ]
        if tour_ids:
            booking_ids = [
                row[0] for row in
                db.query(models.Booking.id).filter(models.Booking.tour_id.in_(tour_ids)).all()
            ]
            if booking_ids:
                payment_ids = [
                    row[0] for row in
                    db.query(models.Payment.id).filter(models.Payment.booking_id.in_(booking_ids)).all()
                ]
                if payment_ids:
                    db.query(models.Refund).filter(models.Refund.payment_id.in_(payment_ids)).delete(synchronize_session=False)
                db.query(models.Payment).filter(models.Payment.booking_id.in_(booking_ids)).delete(synchronize_session=False)
                db.query(models.SupplierPayment).filter(models.SupplierPayment.booking_id.in_(booking_ids)).delete(synchronize_session=False)
                db.query(models.Invoice).filter(models.Invoice.booking_id.in_(booking_ids)).delete(synchronize_session=False)
                db.query(models.BookingParticipant).filter(models.BookingParticipant.booking_id.in_(booking_ids)).delete(synchronize_session=False)
                db.query(models.TripReview).filter(models.TripReview.booking_id.in_(booking_ids)).delete(synchronize_session=False)
                db.query(models.Booking).filter(models.Booking.tour_id.in_(tour_ids)).delete(synchronize_session=False)
            db.query(models.GuideAssignment).filter(models.GuideAssignment.tour_id.in_(tour_ids)).delete(synchronize_session=False)

        # Must run after the booking cleanup above — a completed booking that used
        # this trip's discount code still references it via Booking.discount_id,
        # and deleting the Discount first would hit the same dangling-FK error.
        db.query(models.Discount).filter(models.Discount.trip_id == trip.id).delete()

        db.query(models.Tour).filter(models.Tour.trip_id == trip.id).delete()
        db.delete(trip)
        db.commit()

    @staticmethod
    def add_package(db: Session, trip_id: str, package: schemas.TripPackageCreate) -> models.TripPackage:
        db_package = models.TripPackage(**package.model_dump(), trip_id=trip_id)
        db.add(db_package)
        db.commit()
        db.refresh(db_package)
        return db_package

    @staticmethod
    def get_package(db: Session, trip_id: str, package_id: str) -> Optional[models.TripPackage]:
        return (
            db.query(models.TripPackage)
            .filter(models.TripPackage.id == package_id, models.TripPackage.trip_id == trip_id)
            .first()
        )

    @staticmethod
    def update_package(db: Session, package: models.TripPackage, data: schemas.TripPackageUpdate) -> models.TripPackage:
        for k, v in data.model_dump(exclude_none=True).items():
            setattr(package, k, v)
        db.commit()
        db.refresh(package)
        return package

    @staticmethod
    def delete_package(db: Session, package: models.TripPackage):
        db.delete(package)
        db.commit()

    @staticmethod
    def add_task(db: Session, trip_id: str, task: schemas.ParticipantTaskCreate) -> models.ParticipantTask:
        data = task.model_dump()
        data["options"] = json.dumps(data["options"]) if data.get("options") is not None else None
        if data.get("sort_order") is None:
            # New tasks go to the end of their stage (platform tests 25/11 #2.1).
            data["sort_order"] = TripCRUD._next_task_position(db, trip_id, data.get("stage") or "registration")
        db_task = models.ParticipantTask(**data, trip_id=trip_id)
        db.add(db_task)
        db.commit()
        db.refresh(db_task)
        return db_task

    @staticmethod
    def _next_task_position(db: Session, trip_id: str, stage: str, exclude_id: Optional[str] = None) -> int:
        q = db.query(func.max(models.ParticipantTask.sort_order)).filter(
            models.ParticipantTask.trip_id == trip_id,
            func.coalesce(models.ParticipantTask.stage, "registration") == stage,
        )
        if exclude_id:
            q = q.filter(models.ParticipantTask.id != exclude_id)
        current = q.scalar()
        return (current + 1) if current is not None else 0

    @staticmethod
    def list_tasks(db: Session, trip_id: str) -> List[models.ParticipantTask]:
        """A trip's tasks in admin order: stage, drag & drop position, title."""
        return (
            db.query(models.ParticipantTask)
            .filter(models.ParticipantTask.trip_id == trip_id)
            .order_by(models.ParticipantTask.stage, models.ParticipantTask.sort_order, models.ParticipantTask.title)
            .all()
        )

    @staticmethod
    def reorder_tasks(db: Session, trip_id: str, ids: List[str], stage: Optional[str] = None) -> List[models.ParticipantTask]:
        """Drag & drop: `ids` get positions 0..n-1 (and `stage` when given, for a
        drop into another stage). Unknown ids are ignored."""
        tasks = {
            t.id: t for t in db.query(models.ParticipantTask)
            .filter(models.ParticipantTask.trip_id == trip_id, models.ParticipantTask.id.in_(ids or []))
            .all()
        }
        for position, task_id in enumerate(ids or []):
            task = tasks.get(task_id)
            if task is None:
                continue
            if stage:
                task.stage = stage
            task.sort_order = position
        db.commit()
        return TripCRUD.list_tasks(db, trip_id)

    @staticmethod
    def get_task(db: Session, trip_id: str, task_id: str) -> Optional[models.ParticipantTask]:
        return (
            db.query(models.ParticipantTask)
            .filter(models.ParticipantTask.id == task_id, models.ParticipantTask.trip_id == trip_id)
            .first()
        )

    @staticmethod
    def update_task(db: Session, task: models.ParticipantTask, data: dict) -> models.ParticipantTask:
        if "options" in data:
            data = {**data, "options": json.dumps(data["options"]) if data["options"] is not None else None}
        new_stage = data.get("stage")
        if new_stage and new_stage != (task.stage or "registration") and data.get("sort_order") is None:
            # Moved to another stage: append it at the end of that stage.
            data = {**data, "sort_order": TripCRUD._next_task_position(db, task.trip_id, new_stage, exclude_id=task.id)}
        for k, v in data.items():
            if hasattr(task, k):
                setattr(task, k, v)
        db.commit()
        db.refresh(task)
        return task

    @staticmethod
    def delete_task(db: Session, task: models.ParticipantTask):
        db.delete(task)
        db.commit()


# ════════════════════════════════════════
#  TOUR
# ════════════════════════════════════════
class TourCRUD:
    @staticmethod
    def get_all(
        db: Session, skip: int = 0, limit: int = 100, status: Optional[str] = None,
        trip_id: Optional[str] = None,
    ) -> List[models.Tour]:
        query = db.query(models.Tour)
        if status:
            query = query.filter(models.Tour.status == status)
        if trip_id:
            query = query.filter(models.Tour.trip_id == trip_id)
        return query.offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, tour_id: str) -> Optional[models.Tour]:
        return db.query(models.Tour).filter(models.Tour.id == tour_id).first()

    @staticmethod
    def create(db: Session, data: dict) -> models.Tour:
        tour = models.Tour(**data)
        db.add(tour)
        db.commit()
        db.refresh(tour)
        return tour

    @staticmethod
    def update(db: Session, tour: models.Tour, data: dict) -> models.Tour:
        for k, v in data.items():
            setattr(tour, k, v)
        db.commit()
        db.refresh(tour)
        return tour

    @staticmethod
    def delete(db: Session, tour: models.Tour):
        db.delete(tour)
        db.commit()


# ════════════════════════════════════════
#  CRM CALENDAR EVENT (independent of Tour / Manage Dates)
# ════════════════════════════════════════
class CRMCalendarEventCRUD:
    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 500) -> List[models.CRMCalendarEvent]:
        return db.query(models.CRMCalendarEvent).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, event_id: str) -> Optional[models.CRMCalendarEvent]:
        return db.query(models.CRMCalendarEvent).filter(models.CRMCalendarEvent.id == event_id).first()

    @staticmethod
    def create(db: Session, data: dict) -> models.CRMCalendarEvent:
        event = models.CRMCalendarEvent(**data)
        db.add(event)
        db.commit()
        db.refresh(event)
        return event

    @staticmethod
    def delete(db: Session, event: models.CRMCalendarEvent):
        db.delete(event)
        db.commit()


# ════════════════════════════════════════
#  ITINERARY
# ════════════════════════════════════════
class ItineraryCRUD:
    @staticmethod
    def get_by_trip(db: Session, trip_id: str) -> List[models.Itinerary]:
        return (
            db.query(models.Itinerary)
            .filter(models.Itinerary.trip_id == trip_id)
            .order_by(models.Itinerary.day_number)
            .all()
        )

    @staticmethod
    def get_by_id(db: Session, trip_id: str, itinerary_id: str) -> Optional[models.Itinerary]:
        return (
            db.query(models.Itinerary)
            .filter(models.Itinerary.trip_id == trip_id, models.Itinerary.id == itinerary_id)
            .first()
        )

    @staticmethod
    def create(db: Session, trip_id: str, data: dict) -> models.Itinerary:
        item = models.Itinerary(trip_id=trip_id, **data)
        db.add(item)
        db.commit()
        db.refresh(item)
        return item

    @staticmethod
    def update(db: Session, item: models.Itinerary, data: dict) -> models.Itinerary:
        for k, v in data.items():
            if v is not None:
                setattr(item, k, v)
        db.commit()
        db.refresh(item)
        return item

    @staticmethod
    def reorder(db: Session, trip_id: str, ids: List[str]) -> List[models.Itinerary]:
        """Drag & drop / arrows of the trip wizard's itinerary days (client 05/12,
        Agathe "itinerary days"). `ids` = every day of the trip in its new order.

        The day numbers already in use are handed out again in the new order, so
        a programme that starts at 0 or has a gap keeps it; when they are not
        usable (missing or duplicated numbers) the days become 1..n. One commit:
        the days never end up half renumbered."""
        days = (
            db.query(models.Itinerary)
            .filter(models.Itinerary.trip_id == trip_id)
            .all()
        )
        by_id = {d.id: d for d in days}
        if len(ids) != len(set(ids)) or set(ids) != set(by_id):
            raise ValueError("Send every itinerary day of this trip exactly once.")
        numbers = [d.day_number for d in days]
        if any(n is None for n in numbers) or len(set(numbers)) != len(numbers):
            numbers = list(range(1, len(days) + 1))
        for number, day_id in zip(sorted(numbers), ids):
            by_id[day_id].day_number = number
        db.commit()
        return ItineraryCRUD.get_by_trip(db, trip_id)

    @staticmethod
    def delete(db: Session, item: models.Itinerary):
        db.delete(item)
        db.commit()


# ════════════════════════════════════════
#  LIBRARY BLOCKS
# ════════════════════════════════════════
class LibraryBlockCRUD:
    @staticmethod
    def get_all(
        db: Session,
        block_type: Optional[str] = None,
        search: Optional[str] = None,
        skip: int = 0,
        limit: int = 200,
    ) -> List[models.LibraryBlock]:
        q = db.query(models.LibraryBlock)
        if block_type:
            q = q.filter(models.LibraryBlock.block_type == block_type)
        if search:
            q = q.filter(models.LibraryBlock.name.ilike(f"%{search}%"))
        return q.order_by(models.LibraryBlock.updated_at.desc()).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, block_id: str) -> Optional[models.LibraryBlock]:
        return db.query(models.LibraryBlock).filter(models.LibraryBlock.id == block_id).first()

    @staticmethod
    def create(db: Session, data: dict, owner_id: str) -> models.LibraryBlock:
        user_exists = db.query(models.User.id).filter(models.User.id == owner_id).first()
        valid_owner_id = owner_id if user_exists else None
        block = models.LibraryBlock(**data, owner_id=valid_owner_id)
        db.add(block)
        db.commit()
        db.refresh(block)
        return block

    @staticmethod
    def update(db: Session, block: models.LibraryBlock, data: dict) -> models.LibraryBlock:
        for k, v in data.items():
            setattr(block, k, v)
        db.commit()
        db.refresh(block)
        return block

    @staticmethod
    def delete(db: Session, block: models.LibraryBlock):
        db.delete(block)
        db.commit()

    @staticmethod
    def duplicate(db: Session, block: models.LibraryBlock) -> models.LibraryBlock:
        new_block = models.LibraryBlock(
            name=f"{block.name} (copy)",
            block_type=block.block_type,
            content=block.content,
            owner_id=block.owner_id,
        )
        db.add(new_block)
        db.commit()
        db.refresh(new_block)
        return new_block


# ════════════════════════════════════════
#  ITINERARY DOCUMENTS
# ════════════════════════════════════════
class ItineraryDocCRUD:
    @staticmethod
    def get_all(
        db: Session,
        category: Optional[str] = None,
        status: Optional[str] = None,
        search: Optional[str] = None,
        skip: int = 0,
        limit: int = 200,
    ) -> List[models.ItineraryDoc]:
        q = db.query(models.ItineraryDoc)
        if category:
            q = q.filter(models.ItineraryDoc.category == category)
        if status:
            q = q.filter(cast(models.ItineraryDoc.status, String).ilike(status))
        if search:
            q = q.filter(models.ItineraryDoc.name.ilike(f"%{search}%"))
        return q.order_by(models.ItineraryDoc.updated_at.desc()).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, doc_id: str) -> Optional[models.ItineraryDoc]:
        return db.query(models.ItineraryDoc).filter(models.ItineraryDoc.id == doc_id).first()

    @staticmethod
    def create(db: Session, data: dict, owner_id: str) -> models.ItineraryDoc:
        user_exists = db.query(models.User.id).filter(models.User.id == owner_id).first()
        valid_owner_id = owner_id if user_exists else None
        if "status" in data and data["status"] is not None:
            val = data["status"].value if hasattr(data["status"], "value") else str(data["status"])
            data["status"] = val.upper()
        doc = models.ItineraryDoc(**data, owner_id=valid_owner_id)
        db.add(doc)
        db.commit()
        db.refresh(doc)
        return doc

    @staticmethod
    def update(db: Session, doc: models.ItineraryDoc, data: dict) -> models.ItineraryDoc:
        if "status" in data and data["status"] is not None:
            val = data["status"].value if hasattr(data["status"], "value") else str(data["status"])
            data["status"] = val.upper()
        for k, v in data.items():
            setattr(doc, k, v)
        db.commit()
        db.refresh(doc)
        return doc

    @staticmethod
    def delete(db: Session, doc: models.ItineraryDoc):
        db.delete(doc)
        db.commit()

    @staticmethod
    def duplicate(db: Session, doc: models.ItineraryDoc) -> models.ItineraryDoc:
        new_doc = models.ItineraryDoc(
            name=f"{doc.name} (copy)",
            customer_name=doc.customer_name,
            customer_email=doc.customer_email,
            status=models.ItineraryDocStatus.DRAFT,
            owner_id=doc.owner_id,
            start_date=doc.start_date,
            end_date=doc.end_date,
            category=doc.category,
            description=doc.description,
            trip_id=getattr(doc, "trip_id", None),
            currency=getattr(doc, "currency", "EUR") or "EUR",
        )
        db.add(new_doc)
        db.commit()
        db.refresh(new_doc)
        return new_doc


# ════════════════════════════════════════
#  BOOKING
# ════════════════════════════════════════
_PARTICIPANT_EXTRA_KEYS = ("addons", "insurance", "esim", "dietary")


def _participant_extra_to_fields(extra_data: Optional[str]) -> dict:
    if not extra_data:
        return {"addons": [], "insurance": None, "esim": None, "dietary": None}
    try:
        parsed = json.loads(extra_data)
    except (TypeError, ValueError):
        return {"addons": [], "insurance": None, "esim": None, "dietary": None}
    return {
        "addons": parsed.get("addons") or [],
        "insurance": parsed.get("insurance"),
        "esim": parsed.get("esim"),
        "dietary": parsed.get("dietary"),
    }


def _participant_fields_to_extra(data: dict) -> Optional[str]:
    payload = {k: data.pop(k, None) for k in _PARTICIPANT_EXTRA_KEYS}
    payload = {k: v for k, v in payload.items() if v}
    return json.dumps(payload) if payload else None


def _participant_to_response(
    participant: models.BookingParticipant,
    booking: Optional[models.Booking] = None,
) -> "schemas.BookingParticipantResponse":
    extra = _participant_extra_to_fields(participant.extra_data)
    booking = booking or participant.booking
    package_name = None
    customer_email = None
    payment_status_summary = None
    if booking:
        if getattr(booking, "package", None):
            package_name = booking.package.name
        if getattr(booking, "customer", None):
            customer_email = booking.customer.email
        payments = getattr(booking, "payments", None) or []
        paid = sum(p.amount for p in payments if p.status == "completed")
        if paid <= 0:
            payment_status_summary = "unpaid"
        elif paid < (booking.total_price or 0):
            payment_status_summary = "partial"
        else:
            payment_status_summary = "paid"
    return schemas.BookingParticipantResponse(
        id=participant.id,
        booking_id=participant.booking_id,
        first_name=participant.first_name,
        last_name=participant.last_name,
        passport_number=participant.passport_number,
        dob=participant.dob,
        nationality=participant.nationality,
        email=participant.email,
        phone=participant.phone,
        # Form fields 01/12
        vat_number=participant.vat_number,
        address_street=participant.address_street,
        address_number=participant.address_number,
        address_floor=participant.address_floor,
        postal_code=participant.postal_code,
        city=participant.city,
        province=participant.province,
        country=participant.country,
        preferred_language=participant.preferred_language,
        notes=participant.notes,
        is_lead=participant.is_lead,
        booking_status=booking.status if booking else None,
        customer_email=customer_email,
        package_name=package_name,
        payment_status_summary=payment_status_summary,
        **extra,
    )


class BookingCRUD:
    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.Booking]:
        return db.query(models.Booking).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, booking_id: str) -> Optional[models.Booking]:
        return db.query(models.Booking).filter(models.Booking.id == booking_id).first()

    @staticmethod
    def get_by_customer(db: Session, customer_id: str) -> List[models.Booking]:
        return db.query(models.Booking).filter(models.Booking.customer_id == customer_id).all()

    @staticmethod
    def get_by_trip(db: Session, trip_id: str, status: Optional[str] = None, tour_id: Optional[str] = None) -> List[models.Booking]:
        # tour_id = one departure of the trip. A trip has many departures
        # (tours) and each booking belongs to exactly one, so an upcoming
        # departure must be able to list only its own bookings (16/12).
        query = (
            db.query(models.Booking)
            .join(models.Tour, models.Booking.tour_id == models.Tour.id)
            .filter(models.Tour.trip_id == trip_id)
        )
        if tour_id:
            query = query.filter(models.Booking.tour_id == tour_id)
        if status:
            query = query.filter(models.Booking.status == status)
        return query.order_by(models.Booking.created_at.desc()).all()

    @staticmethod
    def create(db: Session, data: dict) -> models.Booking:
        data = dict(data)
        # Client feedback 26/11: every booking records its balance due date
        # (departure − booking.balanceDueDays) and its traveller count, so the
        # unified payments report never has to guess them.
        if not data.get("balance_due_date") and data.get("tour_id"):
            try:
                from . import site_settings as ss
                tour = db.query(models.Tour).filter(models.Tour.id == data["tour_id"]).first()
                departure = tour.departure_date if tour else None
                if departure is None and tour is not None and tour.trip is not None:
                    departure = tour.trip.start_date
                data["balance_due_date"] = ss.compute_balance_due_date(departure, db=db)
            except Exception as exc:  # noqa: BLE001 — never block a booking on this
                print(f"[Warning] balance_due_date not computed: {exc}")
        booking = models.Booking(**data)
        db.add(booking)
        db.commit()
        db.refresh(booking)
        return booking

    @staticmethod
    def update_status(db: Session, booking: models.Booking, status) -> models.Booking:
        booking.status = status
        db.commit()
        db.refresh(booking)
        # CRM (platform tests 25/11 §3.4): a confirmed booking moves its opportunity to "Booked".
        if getattr(booking.status, "value", booking.status) in ("confirmed", "completed"):
            from .crm_links import safe_sync_booking

            safe_sync_booking(db, booking.id)
            db.refresh(booking)
        return booking

    @staticmethod
    def delete(db: Session, booking: models.Booking):
        db.delete(booking)
        db.commit()

    @staticmethod
    def add_participant(db: Session, booking_id: str, data: dict) -> models.BookingParticipant:
        data = dict(data)
        data["extra_data"] = _participant_fields_to_extra(data)
        participant = models.BookingParticipant(booking_id=booking_id, **data)
        db.add(participant)
        db.commit()
        db.refresh(participant)
        return participant

    @staticmethod
    def get_participants(db: Session, booking_id: str) -> List[models.BookingParticipant]:
        return (
            db.query(models.BookingParticipant)
            .filter(models.BookingParticipant.booking_id == booking_id)
            .all()
        )

    @staticmethod
    def get_participants_by_trip(db: Session, trip_id: str, search: Optional[str] = None, tour_id: Optional[str] = None) -> List[models.BookingParticipant]:
        query = (
            db.query(models.BookingParticipant)
            .join(models.Booking, models.BookingParticipant.booking_id == models.Booking.id)
            .join(models.Tour, models.Booking.tour_id == models.Tour.id)
            .filter(models.Tour.trip_id == trip_id)
        )
        if tour_id:
            query = query.filter(models.Booking.tour_id == tour_id)
        if search:
            like = f"%{search}%"
            query = query.filter(
                (models.BookingParticipant.first_name.ilike(like))
                | (models.BookingParticipant.last_name.ilike(like))
                | (models.BookingParticipant.email.ilike(like))
            )
        return query.all()

    @staticmethod
    def get_trip_summary(db: Session, trip_id: str, tour_id: Optional[str] = None) -> dict:
        bookings = BookingCRUD.get_by_trip(db, trip_id, tour_id=tour_id)
        booking_ids = [b.id for b in bookings]
        participant_count = 0
        if booking_ids:
            participant_count = (
                db.query(models.BookingParticipant)
                .filter(models.BookingParticipant.booking_id.in_(booking_ids))
                .count()
            )
        bookings_by_status = {}
        for b in bookings:
            key = b.status.value if hasattr(b.status, "value") else b.status
            bookings_by_status[key] = bookings_by_status.get(key, 0) + 1
        expected_amount = sum(b.total_price or 0 for b in bookings)
        amount_paid = 0.0
        if booking_ids:
            amount_paid = (
                db.query(func.sum(models.Payment.amount))
                .filter(models.Payment.booking_id.in_(booking_ids), models.Payment.status == "completed")
                .scalar()
            ) or 0.0
        amount_pending = max(expected_amount - amount_paid, 0.0)
        return {
            "participant_count": participant_count,
            "booking_count": len(bookings),
            "bookings_by_status": bookings_by_status,
            "expected_amount": expected_amount,
            "amount_paid": amount_paid,
            "amount_pending": amount_pending,
        }


# ════════════════════════════════════════
#  PAYMENT
# ════════════════════════════════════════
# Payment.status values meaning the money was received at some point (it may
# have been refunded since: refunded / partially_refunded keep their paid_at).
# "partial" is a legacy value some readers still accept.
PAID_STATUSES = ("completed", "partially_refunded", "refunded", "partial")
# Statuses that mark the moment a payment becomes paid (sets paid_at).
_PAYMENT_SETTLED_STATUSES = ("completed", "partial")


def _utcnow():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)


class PaymentCRUD:
    @staticmethod
    def create(db: Session, data: dict) -> models.Payment:
        payment = models.Payment(**data)
        if payment.paid_at is None and (payment.status or "") in _PAYMENT_SETTLED_STATUSES:
            payment.paid_at = _utcnow()
        db.add(payment)
        db.commit()
        db.refresh(payment)
        return payment

    @staticmethod
    def get_by_id(db: Session, payment_id: str) -> Optional[models.Payment]:
        return db.query(models.Payment).filter(models.Payment.id == payment_id).first()

    @staticmethod
    def get_by_idempotency_key(db: Session, key: str) -> Optional[models.Payment]:
        if not key:
            return None
        return db.query(models.Payment).filter(models.Payment.idempotency_key == key).first()

    @staticmethod
    def get_by_stripe_intent_id(db: Session, intent_id: str) -> Optional[models.Payment]:
        if not intent_id:
            return None
        return db.query(models.Payment).filter(
            (models.Payment.stripe_payment_intent_id == intent_id) | (models.Payment.provider_ref == intent_id)
        ).first()

    @staticmethod
    def get_by_booking(db: Session, booking_id: str) -> List[models.Payment]:
        return db.query(models.Payment).filter(models.Payment.booking_id == booking_id).all()

    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.Payment]:
        return db.query(models.Payment).order_by(models.Payment.created_at.desc()).offset(skip).limit(limit).all()

    @staticmethod
    def update_status(
        db: Session, payment: models.Payment, status: str, provider_ref: Optional[str] = None
    ) -> models.Payment:
        payment.status = status
        if provider_ref:
            payment.provider_ref = provider_ref
        if status in _PAYMENT_SETTLED_STATUSES and payment.paid_at is None:
            payment.paid_at = _utcnow()
        db.commit()
        db.refresh(payment)
        return payment

    @staticmethod
    def update_refund_info(
        db: Session, payment: models.Payment, refund_status: str, refunded_amount: float
    ) -> models.Payment:
        payment.refund_status = refund_status
        payment.refunded_amount = refunded_amount
        if refund_status == "refunded" and payment.status == "completed":
            payment.status = "refunded"
        elif refund_status == "partial":
            payment.status = "partially_refunded"
        db.commit()
        db.refresh(payment)
        return payment


# cf261126 payments
def recalc_booking_paid_totals(db: Session, booking: models.Booking) -> float:
    """Recompute a booking's paid total and outstanding balance from its ledger.

    paid = sum of (amount − refunded_amount) over the booking's payments whose
    status is in PAID_STATUSES (admin "record payment", gateway payments and
    payment-link payments alike); balance_due = total_price − paid, never below 0.
    Sets ``booking.deposit_paid`` / ``booking.balance_due`` without committing:
    the caller owns the transaction. Returns the paid total."""
    rows = (
        db.query(models.Payment)
        .filter(models.Payment.booking_id == booking.id, models.Payment.status.in_(PAID_STATUSES))
        .all()
    )
    paid = round(sum(max((p.amount or 0.0) - (p.refunded_amount or 0.0), 0.0) for p in rows), 2)
    booking.deposit_paid = paid
    booking.balance_due = round(max((booking.total_price or 0.0) - paid, 0.0), 2)
    return paid


class PaymentLinkCRUD:
    @staticmethod
    def create(db: Session, data: dict, created_by: Optional[str] = None) -> models.PaymentLink:
        import secrets
        from datetime import datetime, timedelta, timezone
        
        token = secrets.token_urlsafe(32)
        while db.query(models.PaymentLink).filter(models.PaymentLink.token == token).first():
            token = secrets.token_urlsafe(32)
            
        expires_at = data.get("expires_at")
        if not expires_at:
            hours = int(data.get("expires_in_hours") or 72)
            expires_at = datetime.now(timezone.utc) + timedelta(hours=hours)

        import uuid
        link = models.PaymentLink(
            id=data.get("id") or str(uuid.uuid4()),
            token=token,
            client_name=data["client_name"],
            client_email=data["client_email"],
            client_phone=data.get("client_phone"),
            tour_reference=data.get("tour_reference"),
            description=data.get("description"),
            amount=float(data["amount"]),
            currency=(data.get("currency") or "EUR").upper(),
            status="pending",
            expires_at=expires_at,
            booking_id=(data.get("booking_id") or None),
            created_by=created_by,
        )
        db.add(link)
        db.commit()
        db.refresh(link)
        return link

    @staticmethod
    def resolve_booking_id(db: Session, link: models.PaymentLink) -> Optional[str]:
        """The booking a payment link collects money for: its booking_id, else a
        booking whose id / "BK-XXXXXXXX" / "#XXXXXXXX" reference matches
        tour_reference exactly once. None when nothing matches unambiguously."""
        import re
        if link.booking_id:
            return link.booking_id
        ref = (link.tour_reference or "").strip()
        if not ref:
            return None
        hit = db.query(models.Booking.id).filter(models.Booking.id == ref).first()
        if hit:
            return hit[0]
        m = re.match(r"^(?:BK-|#)?([0-9a-fA-F]{8})$", ref)
        if not m:
            return None
        rows = (
            db.query(models.Booking.id)
            .filter(models.Booking.id.like(f"{m.group(1).lower()}%"))
            .limit(2)
            .all()
        )
        return rows[0][0] if len(rows) == 1 else None

    @staticmethod
    def get_by_id(db: Session, link_id: str) -> Optional[models.PaymentLink]:
        clean_id = (link_id or "").strip()
        if not clean_id:
            return None
        link = db.query(models.PaymentLink).filter(
            (models.PaymentLink.id == clean_id) | (models.PaymentLink.token == clean_id)
        ).first()
        if link:
            PaymentLinkCRUD._auto_check_expiry(db, link)
        return link

    @staticmethod
    def get_by_token(db: Session, token: str) -> Optional[models.PaymentLink]:
        clean_token = (token or "").strip()
        if not clean_token:
            return None
        link = db.query(models.PaymentLink).filter(
            (models.PaymentLink.token == clean_token) | (models.PaymentLink.id == clean_token)
        ).first()
        if link:
            PaymentLinkCRUD._auto_check_expiry(db, link)
        return link

    @staticmethod
    def _auto_check_expiry(db: Session, link: models.PaymentLink) -> models.PaymentLink:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        if link.status == "pending" and link.expires_at:
            exp = link.expires_at if link.expires_at.tzinfo else link.expires_at.replace(tzinfo=timezone.utc)
            if now > exp:
                link.status = "expired"
                db.commit()
                db.refresh(link)
        return link

    @staticmethod
    def list(
        db: Session,
        skip: int = 0,
        limit: int = 100,
        status: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[models.PaymentLink]:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        db.query(models.PaymentLink).filter(
            models.PaymentLink.status == "pending",
            models.PaymentLink.expires_at < now,
        ).update({"status": "expired"}, synchronize_session=False)
        db.commit()

        q = db.query(models.PaymentLink)
        if status and status.lower() != "all":
            q = q.filter(models.PaymentLink.status == status.lower())
        if search:
            term = f"%{search.strip()}%"
            q = q.filter(
                (models.PaymentLink.client_name.ilike(term)) |
                (models.PaymentLink.client_email.ilike(term)) |
                (models.PaymentLink.tour_reference.ilike(term)) |
                (models.PaymentLink.provider_ref.ilike(term))
            )
        return q.order_by(models.PaymentLink.created_at.desc()).offset(skip).limit(limit).all()

    @staticmethod
    def count(
        db: Session,
        status: Optional[str] = None,
        search: Optional[str] = None,
    ) -> int:
        q = db.query(models.PaymentLink)
        if status and status.lower() != "all":
            q = q.filter(models.PaymentLink.status == status.lower())
        if search:
            term = f"%{search.strip()}%"
            q = q.filter(
                (models.PaymentLink.client_name.ilike(term)) |
                (models.PaymentLink.client_email.ilike(term)) |
                (models.PaymentLink.tour_reference.ilike(term)) |
                (models.PaymentLink.provider_ref.ilike(term))
            )
        return q.count()

    @staticmethod
    def cancel(db: Session, link: models.PaymentLink) -> models.PaymentLink:
        if link.status == "pending":
            link.status = "cancelled"
            db.commit()
            db.refresh(link)
        return link

    @staticmethod
    def _sync_payer_contact(db: Session, link: models.PaymentLink) -> None:
        """Add the payer to Database -> Contacts (name, email, phone), like the
        website bookings and inquiries do. No marketing consent is granted.
        Runs after the payment is committed and never raises."""
        email = (link.client_email or "").strip()
        if not email:
            return
        try:
            from backend.brevo_services.app.identity import resolve_or_create_contact

            parts = (link.client_name or "").strip().split(None, 1)
            with db.begin_nested():
                resolve_or_create_contact(
                    db,
                    email,
                    first_name=parts[0] if parts else None,
                    last_name=parts[1] if len(parts) > 1 else None,
                    phone=(link.client_phone or "").strip() or None,
                    source="Payment link",
                )
            db.commit()
        except Exception as contact_err:  # noqa: BLE001 — the payment is already saved
            db.rollback()
            print(f"[Warning] Could not add the payer of payment link {link.id} to contacts: {contact_err}")

    @staticmethod
    def mark_paid(
        db: Session,
        link: models.PaymentLink,
        payment_method: str,
        provider_ref: str,
        raw_metadata: Optional[str] = None,
    ) -> models.PaymentLink:
        from datetime import datetime, timezone
        if link.status == "paid":
            return link
            
        link.status = "paid"
        link.paid_at = datetime.now(timezone.utc)
        link.payment_method = payment_method
        link.provider_ref = provider_ref
        
        try:
            import uuid
            booking_id = None
            try:
                booking_id = PaymentLinkCRUD.resolve_booking_id(db, link)
            except Exception as ref_err:  # noqa: BLE001 — never block the ledger entry
                print(f"[Warning] Could not resolve booking for payment link {link.id}: {ref_err}")
            payment = models.Payment(
                id=str(uuid.uuid4()),
                booking_id=booking_id,
                payment_link_id=link.id,
                amount=link.amount,
                currency=link.currency,
                method=payment_method,
                status="completed",
                paid_at=link.paid_at,
                provider_ref=provider_ref,
                customer_name=link.client_name,
                customer_email=link.client_email,
                raw_metadata=raw_metadata,
            )
            if payment_method == "stripe":
                payment.stripe_payment_intent_id = provider_ref
            db.add(payment)
            db.flush()
            link.payment_id = payment.id
        except Exception as e:
            print(f"[Warning] Failed to log payment ledger entry for payment link {link.id}: {e}")
            booking_id = None

        # cf261126 payments: a paid link that belongs to a booking updates that
        # booking's paid total and balance, like an admin-recorded payment does.
        booking = None
        if booking_id:
            try:
                booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
                if booking is not None:
                    db.flush()
                    recalc_booking_paid_totals(db, booking)
            except Exception as recalc_err:  # noqa: BLE001 — never lose the paid link
                print(f"[Warning] Could not update booking totals for payment link {link.id}: {recalc_err}")
                booking = None

        db.commit()
        db.refresh(link)
        PaymentLinkCRUD._sync_payer_contact(db, link)
        if booking is not None:
            # Unlocks payment-gated participant-task stages and syncs the CRM
            # opportunity, as for an admin-recorded payment. Never raises.
            from .participant_tasks import on_booking_event

            on_booking_event(db, booking.id)
        return link


class SupplierPaymentCRUD:
    @staticmethod
    def create(db: Session, data: dict) -> models.SupplierPayment:
        sp = models.SupplierPayment(**data)
        db.add(sp)
        db.commit()
        db.refresh(sp)
        return sp

    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.SupplierPayment]:
        return db.query(models.SupplierPayment).order_by(models.SupplierPayment.created_at.desc()).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_booking(db: Session, booking_id: str) -> List[models.SupplierPayment]:
        return db.query(models.SupplierPayment).filter(models.SupplierPayment.booking_id == booking_id).all()


class PayoutAccountCRUD:
    @staticmethod
    def create(db: Session, data: dict) -> models.PayoutAccount:
        pa = models.PayoutAccount(**data)
        db.add(pa)
        db.commit()
        db.refresh(pa)
        return pa

    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.PayoutAccount]:
        return db.query(models.PayoutAccount).order_by(models.PayoutAccount.created_at.desc()).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, account_id: str) -> Optional[models.PayoutAccount]:
        return db.query(models.PayoutAccount).filter(models.PayoutAccount.id == account_id).first()


class PayoutCRUD:
    @staticmethod
    def create(db: Session, data: dict) -> models.Payout:
        payout = models.Payout(**data)
        db.add(payout)
        db.commit()
        db.refresh(payout)
        return payout

    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.Payout]:
        return db.query(models.Payout).order_by(models.Payout.created_at.desc()).offset(skip).limit(limit).all()


class VirtualCardCRUD:
    @staticmethod
    def create(db: Session, data: dict) -> models.VirtualCard:
        card = models.VirtualCard(**data)
        db.add(card)
        db.commit()
        db.refresh(card)
        return card

    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.VirtualCard]:
        return db.query(models.VirtualCard).order_by(models.VirtualCard.created_at.desc()).offset(skip).limit(limit).all()



# ════════════════════════════════════════
#  DISCOUNT
# ════════════════════════════════════════
class DiscountCRUD:
    @staticmethod
    def get_by_code(db: Session, code: str) -> Optional[models.Discount]:
        # Unique 02/12: codes are unique ignoring case / blanks
        # (uq_we_travel_discounts_code_ci) — customers type them in any case
        # (MOT already matched them case-insensitively). Exact match wins.
        if not code:
            return None
        exact = db.query(models.Discount).filter(models.Discount.code == code).first()
        if exact is not None:
            return exact
        key = code.strip().lower()
        if not key:
            return None
        return db.query(models.Discount).filter(func.lower(func.trim(models.Discount.code)) == key).first()

    @staticmethod
    def get_by_id(db: Session, discount_id: str) -> Optional[models.Discount]:
        return db.query(models.Discount).filter(models.Discount.id == discount_id).first()

    @staticmethod
    def create(db: Session, data: dict) -> models.Discount:
        discount = models.Discount(**data)
        db.add(discount)
        try:
            db.commit()
        except IntegrityError as exc:
            # Same code created twice at once (unique code index) — 400 like
            # the "Discount code already exists" pre-check of both routers.
            db.rollback()
            from .unique_constraints_021226 import violated_constraint
            if "code" not in (violated_constraint(exc) or ""):
                raise
            from fastapi import HTTPException
            raise HTTPException(status_code=400, detail="Discount code already exists")
        db.refresh(discount)
        return discount

    @staticmethod
    def increment_usage(db: Session, discount: models.Discount) -> models.Discount:
        discount.used_count += 1
        db.commit()
        db.refresh(discount)
        return discount

    @staticmethod
    def list_global(db: Session) -> List[models.Discount]:
        return db.query(models.Discount).filter(models.Discount.trip_id.is_(None)).order_by(models.Discount.created_at.desc()).all()

    @staticmethod
    def list_for_trip(db: Session, trip_id: str) -> List[models.Discount]:
        return db.query(models.Discount).filter(models.Discount.trip_id == trip_id).order_by(models.Discount.created_at.desc()).all()

    @staticmethod
    def update(db: Session, discount: models.Discount, data: dict) -> models.Discount:
        for k, v in data.items():
            if v is not None or k in ("max_uses", "expires_at", "valid_from", "valid_before_days_from_trip_start"):
                setattr(discount, k, v)
        db.commit()
        db.refresh(discount)
        return discount

    @staticmethod
    def delete(db: Session, discount: models.Discount) -> None:
        db.delete(discount)
        db.commit()

    @staticmethod
    def check_validity(discount: models.Discount, tour_departure_date=None) -> Optional[str]:
        """Returns an error string if the code can't be used right now, else None."""
        if discount.max_uses and discount.used_count >= discount.max_uses:
            return "Discount usage limit reached"
        vtype = discount.validity_type or "always"
        now = datetime.now(timezone.utc)
        if vtype == "dates":
            if discount.valid_from:
                vf = discount.valid_from if discount.valid_from.tzinfo else discount.valid_from.replace(tzinfo=timezone.utc)
                if now < vf:
                    return "Discount code is not active yet"
            if discount.expires_at:
                ve = discount.expires_at if discount.expires_at.tzinfo else discount.expires_at.replace(tzinfo=timezone.utc)
                if now > ve:
                    return "Discount code expired"
        elif vtype == "trip_start":
            if discount.valid_before_days_from_trip_start is not None and tour_departure_date:
                dep = tour_departure_date if tour_departure_date.tzinfo else tour_departure_date.replace(tzinfo=timezone.utc)
                cutoff = dep - timedelta(days=discount.valid_before_days_from_trip_start)
                if now > cutoff:
                    return f"Discount code must be used at least {discount.valid_before_days_from_trip_start} day(s) before departure"
        return None

    @staticmethod
    def get_applicable(db: Session, code: str, trip_id: Optional[str]) -> Optional[models.Discount]:
        """A code is usable on a trip if it's global (trip_id NULL) or scoped to
        this exact trip. A trip-specific code from a different trip never matches."""
        discount = DiscountCRUD.get_by_code(db, code)
        if not discount:
            return None
        if discount.trip_id and discount.trip_id != trip_id:
            return None
        return discount


# ════════════════════════════════════════
#  INVOICE
# ════════════════════════════════════════
class InvoiceCRUD:
    @staticmethod
    def get_by_booking(db: Session, booking_id: str) -> Optional[models.Invoice]:
        return db.query(models.Invoice).filter(models.Invoice.booking_id == booking_id).first()

    @staticmethod
    def create(db: Session, booking_id: str, number: str) -> models.Invoice:
        invoice = models.Invoice(booking_id=booking_id, number=number)
        db.add(invoice)
        db.commit()
        db.refresh(invoice)
        return invoice


# ════════════════════════════════════════
#  GUIDE
# ════════════════════════════════════════
class GuideCRUD:
    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.Guide]:
        return db.query(models.Guide).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, guide_id: str) -> Optional[models.Guide]:
        return db.query(models.Guide).filter(models.Guide.id == guide_id).first()

    @staticmethod
    def create(db: Session, data: dict) -> models.Guide:
        guide = models.Guide(**data)
        db.add(guide)
        db.commit()
        db.refresh(guide)
        return guide

    @staticmethod
    def get_assignments(db: Session, guide_id: str) -> List[models.GuideAssignment]:
        return (
            db.query(models.GuideAssignment)
            .filter(models.GuideAssignment.guide_id == guide_id)
            .all()
        )

    @staticmethod
    def create_assignment(db: Session, guide_id: str, tour_id: str) -> models.GuideAssignment:
        assignment = models.GuideAssignment(guide_id=guide_id, tour_id=tour_id)
        db.add(assignment)
        db.commit()
        db.refresh(assignment)
        return assignment

    @staticmethod
    def get_assignment_by_id(db: Session, assignment_id: str) -> Optional[models.GuideAssignment]:
        return (
            db.query(models.GuideAssignment)
            .filter(models.GuideAssignment.id == assignment_id)
            .first()
        )

    @staticmethod
    def update_assignment(
        db: Session, assignment: models.GuideAssignment, data: dict
    ) -> models.GuideAssignment:
        for k, v in data.items():
            setattr(assignment, k, v)
        db.commit()
        db.refresh(assignment)
        return assignment


# ════════════════════════════════════════
#  SUPPLIER
# ════════════════════════════════════════
class SupplierCRUD:
    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.Supplier]:
        return db.query(models.Supplier).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, supplier_id: str) -> Optional[models.Supplier]:
        return db.query(models.Supplier).filter(models.Supplier.id == supplier_id).first()

    @staticmethod
    def create(db: Session, data: dict) -> models.Supplier:
        supplier = models.Supplier(**data)
        db.add(supplier)
        db.commit()
        db.refresh(supplier)
        return supplier

    @staticmethod
    def get_services(db: Session, supplier_id: str) -> List[models.SupplierService]:
        return (
            db.query(models.SupplierService)
            .filter(models.SupplierService.supplier_id == supplier_id)
            .all()
        )

    @staticmethod
    def add_service(db: Session, supplier_id: str, data: dict) -> models.SupplierService:
        service = models.SupplierService(supplier_id=supplier_id, **data)
        db.add(service)
        db.commit()
        db.refresh(service)
        return service


# ════════════════════════════════════════
#  CONTENT
# ════════════════════════════════════════
class BlogPostCRUD:
    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.BlogPost]:
        # Newest first (stable for the admin list and the website's index).
        return (
            db.query(models.BlogPost)
            .order_by(models.BlogPost.published_at.desc().nullslast(), models.BlogPost.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    @staticmethod
    def get_by_slug(db: Session, slug: str) -> Optional[models.BlogPost]:
        return db.query(models.BlogPost).filter(models.BlogPost.slug == slug).first()

    @staticmethod
    def get_by_wp_post_id(db: Session, wp_post_id: int) -> Optional[models.BlogPost]:
        return db.query(models.BlogPost).filter(models.BlogPost.wp_post_id == wp_post_id).first()

    @staticmethod
    def create(db: Session, data: dict) -> models.BlogPost:
        post = models.BlogPost(**data)
        db.add(post)
        db.commit()
        db.refresh(post)
        return post

    @staticmethod
    def update(db: Session, post: models.BlogPost, data: dict) -> models.BlogPost:
        for k, v in data.items():
            setattr(post, k, v)
        db.commit()
        db.refresh(post)
        return post


# ════════════════════════════════════════
#  AI
# ════════════════════════════════════════
class AIConversationCRUD:
    @staticmethod
    def get_by_user(db: Session, user_id: str) -> List[models.AIConversation]:
        return (
            db.query(models.AIConversation)
            .filter(models.AIConversation.user_id == user_id)
            .all()
        )

    @staticmethod
    def get_by_id(db: Session, conversation_id: str) -> Optional[models.AIConversation]:
        return (
            db.query(models.AIConversation)
            .filter(models.AIConversation.id == conversation_id)
            .first()
        )

    @staticmethod
    def create(db: Session, user_id: str, context: Optional[str] = None) -> models.AIConversation:
        convo = models.AIConversation(user_id=user_id, context=context)
        db.add(convo)
        db.commit()
        db.refresh(convo)
        return convo

    @staticmethod
    def add_message(
        db: Session, conversation_id: str, role: str, content: str
    ) -> models.AIMessage:
        msg = models.AIMessage(conversation_id=conversation_id, role=role, content=content)
        db.add(msg)
        db.commit()
        db.refresh(msg)
        return msg


class KnowledgeDocCRUD:
    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.KnowledgeDoc]:
        return db.query(models.KnowledgeDoc).offset(skip).limit(limit).all()

    @staticmethod
    def create(db: Session, data: dict) -> models.KnowledgeDoc:
        doc = models.KnowledgeDoc(**data)
        db.add(doc)
        db.commit()
        db.refresh(doc)
        return doc


# ════════════════════════════════════════
#  REFUND
# ════════════════════════════════════════
class RefundCRUD:
    @staticmethod
    def create(db: Session, payment_id: str, amount: float, reason: Optional[str] = None) -> models.Refund:
        refund = models.Refund(payment_id=payment_id, amount=amount, reason=reason, status="pending")
        db.add(refund)
        db.commit()
        db.refresh(refund)
        return refund

    @staticmethod
    def get_by_payment(db: Session, payment_id: str) -> List[models.Refund]:
        return db.query(models.Refund).filter(models.Refund.payment_id == payment_id).all()

    @staticmethod
    def update_status(db: Session, refund: models.Refund, status: str) -> models.Refund:
        refund.status = status
        db.commit()
        db.refresh(refund)
        return refund


# ════════════════════════════════════════
#  PASSWORD RESET
# ════════════════════════════════════════
class PasswordResetCRUD:
    @staticmethod
    def create(db: Session, user_id: str, token: str, expires_at) -> models.PasswordResetToken:
        prt = models.PasswordResetToken(user_id=user_id, token=token, expires_at=expires_at)
        db.add(prt)
        db.commit()
        db.refresh(prt)
        return prt

    @staticmethod
    def get_by_token(db: Session, token: str) -> Optional[models.PasswordResetToken]:
        return db.query(models.PasswordResetToken).filter(
            models.PasswordResetToken.token == token
        ).first()

    @staticmethod
    def mark_used(db: Session, prt: models.PasswordResetToken):
        prt.used = True
        db.commit()

    @staticmethod
    def delete_for_user(db: Session, user_id: str):
        db.query(models.PasswordResetToken).filter(
            models.PasswordResetToken.user_id == user_id
        ).delete()
        db.commit()


# ════════════════════════════════════════
#  TEAM MEMBERS
# ════════════════════════════════════════
class TeamMemberCRUD:
    @staticmethod
    def get_all(db: Session, owner_id: str) -> List[models.TeamMember]:
        return db.query(models.TeamMember).filter(models.TeamMember.owner_id == owner_id).all()

    @staticmethod
    def get_by_id(db: Session, member_id: str) -> Optional[models.TeamMember]:
        return db.query(models.TeamMember).filter(models.TeamMember.id == member_id).first()

    @staticmethod
    def create(db: Session, owner_id: str, data: dict) -> models.TeamMember:
        member = models.TeamMember(owner_id=owner_id, **data)
        db.add(member)
        db.commit()
        db.refresh(member)
        return member

    @staticmethod
    def update(db: Session, member: models.TeamMember, data: dict) -> models.TeamMember:
        for k, v in data.items():
            setattr(member, k, v)
        db.commit()
        db.refresh(member)
        return member

    @staticmethod
    def delete(db: Session, member: models.TeamMember):
        db.delete(member)
        db.commit()


# ════════════════════════════════════════
#  TRIP REVIEWS
# ════════════════════════════════════════
class TripReviewCRUD:
    @staticmethod
    def get_all(db: Session, skip: int = 0, limit: int = 100) -> List[models.TripReview]:
        return db.query(models.TripReview).order_by(models.TripReview.created_at.desc()).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, review_id: str) -> Optional[models.TripReview]:
        return db.query(models.TripReview).filter(models.TripReview.id == review_id).first()

    @staticmethod
    def get_by_trip(db: Session, trip_id: str) -> List[models.TripReview]:
        return db.query(models.TripReview).filter(models.TripReview.trip_id == trip_id).all()

    @staticmethod
    def get_by_reviewer(db: Session, reviewer_id: str) -> List[models.TripReview]:
        return db.query(models.TripReview).filter(models.TripReview.reviewer_id == reviewer_id).all()

    @staticmethod
    def create(db: Session, reviewer_id: str, data: dict) -> models.TripReview:
        review = models.TripReview(reviewer_id=reviewer_id, **data)
        db.add(review)
        db.commit()
        db.refresh(review)
        return review

    @staticmethod
    def update(db: Session, review: models.TripReview, data: dict) -> models.TripReview:
        for k, v in data.items():
            setattr(review, k, v)
        db.commit()
        db.refresh(review)
        return review

    @staticmethod
    def delete(db: Session, review: models.TripReview):
        db.delete(review)
        db.commit()


# ════════════════════════════════════════
#  REFERENCES
# ════════════════════════════════════════
class ReferenceCRUD:
    @staticmethod
    def get_received(db: Session, user_id: str) -> List[models.Reference]:
        return db.query(models.Reference).filter(models.Reference.to_user_id == user_id).all()

    @staticmethod
    def get_written(db: Session, user_id: str) -> List[models.Reference]:
        return db.query(models.Reference).filter(models.Reference.from_user_id == user_id).all()

    @staticmethod
    def get_by_id(db: Session, ref_id: str) -> Optional[models.Reference]:
        return db.query(models.Reference).filter(models.Reference.id == ref_id).first()

    @staticmethod
    def create(db: Session, from_user_id: str, data: dict) -> models.Reference:
        ref = models.Reference(from_user_id=from_user_id, **data)
        db.add(ref)
        db.commit()
        db.refresh(ref)
        return ref

    @staticmethod
    def update(db: Session, ref: models.Reference, data: dict) -> models.Reference:
        for k, v in data.items():
            setattr(ref, k, v)
        db.commit()
        db.refresh(ref)
        return ref

    @staticmethod
    def delete(db: Session, ref: models.Reference):
        db.delete(ref)
        db.commit()


# ════════════════════════════════════════
#  PAYMENT METHODS
# ════════════════════════════════════════
class PaymentMethodCRUD:
    @staticmethod
    def get_all(db: Session, user_id: str) -> List[models.PaymentMethod]:
        return db.query(models.PaymentMethod).filter(models.PaymentMethod.user_id == user_id).all()

    @staticmethod
    def get_by_id(db: Session, method_id: str) -> Optional[models.PaymentMethod]:
        return db.query(models.PaymentMethod).filter(models.PaymentMethod.id == method_id).first()

    @staticmethod
    def create(db: Session, user_id: str, data: dict) -> models.PaymentMethod:
        method = models.PaymentMethod(user_id=user_id, **data)
        db.add(method)
        db.commit()
        db.refresh(method)
        return method

    @staticmethod
    def set_default(db: Session, user_id: str, method_id: str) -> Optional[models.PaymentMethod]:
        db.query(models.PaymentMethod).filter(models.PaymentMethod.user_id == user_id).update({"is_default": False})
        method = db.query(models.PaymentMethod).filter(models.PaymentMethod.id == method_id).first()
        if method:
            method.is_default = True
            db.commit()
            db.refresh(method)
        return method

    @staticmethod
    def delete(db: Session, method: models.PaymentMethod):
        db.delete(method)
        db.commit()


# ════════════════════════════════════════
#  PARTNER HUB
# ════════════════════════════════════════
class PartnerHubCRUD:
    @staticmethod
    def get_by_user(db: Session, user_id: str) -> Optional[models.PartnerHub]:
        return db.query(models.PartnerHub).filter(models.PartnerHub.user_id == user_id).first()

    @staticmethod
    def upsert(db: Session, user_id: str, data: dict) -> models.PartnerHub:
        hub = db.query(models.PartnerHub).filter(models.PartnerHub.user_id == user_id).first()
        if hub:
            for k, v in data.items():
                setattr(hub, k, v)
        else:
            hub = models.PartnerHub(user_id=user_id, **data)
            db.add(hub)
        db.commit()
        db.refresh(hub)
        return hub


# ════════════════════════════════════════
#  TRUST VERIFICATION
# ════════════════════════════════════════
class TrustVerificationCRUD:
    @staticmethod
    def get_by_user(db: Session, user_id: str) -> Optional[models.TrustVerification]:
        return db.query(models.TrustVerification).filter(models.TrustVerification.user_id == user_id).first()

    @staticmethod
    def upsert(db: Session, user_id: str, data: dict) -> models.TrustVerification:
        tv = db.query(models.TrustVerification).filter(models.TrustVerification.user_id == user_id).first()
        if tv:
            for k, v in data.items():
                setattr(tv, k, v)
            verified_flags = [tv.identity_verified, tv.email_verified, tv.phone_verified, tv.business_verified]
            tv.trust_level = sum(verified_flags)
        else:
            tv = models.TrustVerification(user_id=user_id, **data)
            db.add(tv)
        db.commit()
        db.refresh(tv)
        return tv


# ════════════════════════════════════════
#  NOTIFICATION SETTINGS
# ════════════════════════════════════════
class NotificationSettingsCRUD:
    @staticmethod
    def get_by_user(db: Session, user_id: str) -> Optional[models.NotificationSettings]:
        return db.query(models.NotificationSettings).filter(models.NotificationSettings.user_id == user_id).first()

    @staticmethod
    def upsert(db: Session, user_id: str, data: dict) -> models.NotificationSettings:
        ns = db.query(models.NotificationSettings).filter(models.NotificationSettings.user_id == user_id).first()
        if ns:
            for k, v in data.items():
                setattr(ns, k, v)
        else:
            ns = models.NotificationSettings(user_id=user_id, **data)
            db.add(ns)
        db.commit()
        db.refresh(ns)
        return ns


# ════════════════════════════════════════
#  WIDGET CONFIG
# ════════════════════════════════════════
class WidgetConfigCRUD:
    @staticmethod
    def get_by_user(db: Session, user_id: str) -> Optional[models.WidgetConfig]:
        return db.query(models.WidgetConfig).filter(models.WidgetConfig.user_id == user_id).first()

    @staticmethod
    def upsert(db: Session, user_id: str, data: dict) -> models.WidgetConfig:
        wc = db.query(models.WidgetConfig).filter(models.WidgetConfig.user_id == user_id).first()
        if wc:
            for k, v in data.items():
                setattr(wc, k, v)
        else:
            wc = models.WidgetConfig(user_id=user_id, **data)
            db.add(wc)
        db.commit()
        db.refresh(wc)
        return wc

    @staticmethod
    def set_api_key(db: Session, user_id: str, api_key: str) -> Optional[models.WidgetConfig]:
        wc = db.query(models.WidgetConfig).filter(models.WidgetConfig.user_id == user_id).first()
        if not wc:
            wc = models.WidgetConfig(user_id=user_id, api_key=api_key)
            db.add(wc)
        else:
            wc.api_key = api_key
        db.commit()
        db.refresh(wc)
        return wc


# ════════════════════════════════════════
#  CRM EMAIL SETTINGS
# ════════════════════════════════════════
class CRMEmailSettingsCRUD:
    @staticmethod
    def get_by_user(db: Session, user_id: str) -> Optional[models.CRMEmailSettings]:
        return db.query(models.CRMEmailSettings).filter(models.CRMEmailSettings.user_id == user_id).first()

    @staticmethod
    def upsert(db: Session, user_id: str, data: dict) -> models.CRMEmailSettings:
        ces = db.query(models.CRMEmailSettings).filter(models.CRMEmailSettings.user_id == user_id).first()
        if ces:
            for k, v in data.items():
                setattr(ces, k, v)
        else:
            ces = models.CRMEmailSettings(user_id=user_id, **data)
            db.add(ces)
        db.commit()
        db.refresh(ces)
        return ces

    @staticmethod
    def disconnect(db: Session, user_id: str) -> Optional[models.CRMEmailSettings]:
        ces = db.query(models.CRMEmailSettings).filter(models.CRMEmailSettings.user_id == user_id).first()
        if ces:
            ces.is_connected = False
            ces.sync_enabled = False
            ces.access_token = None
            ces.refresh_token = None
            ces.provider = None
            ces.email_address = None
            db.commit()
            db.refresh(ces)
        return ces


# ════════════════════════════════════════
#  NETWORK — MARKETPLACE POSTS
# ════════════════════════════════════════
class MarketplacePostCRUD:
    @staticmethod
    def get_all(db: Session, type: Optional[str] = None, skip: int = 0, limit: int = 50) -> List[models.MarketplacePost]:
        query = db.query(models.MarketplacePost)
        if type:
            query = query.filter(models.MarketplacePost.type == type)
        return query.order_by(models.MarketplacePost.created_at.desc()).offset(skip).limit(limit).all()

    @staticmethod
    def get_by_id(db: Session, post_id: str) -> Optional[models.MarketplacePost]:
        return db.query(models.MarketplacePost).filter(models.MarketplacePost.id == post_id).first()

    @staticmethod
    def create(db: Session, user_id: str, data: dict) -> models.MarketplacePost:
        post = models.MarketplacePost(user_id=user_id, **data)
        db.add(post)
        db.commit()
        db.refresh(post)
        return post

    @staticmethod
    def delete(db: Session, post: models.MarketplacePost):
        db.delete(post)
        db.commit()


# ════════════════════════════════════════
#  NETWORK — CONNECTION REQUESTS
# ════════════════════════════════════════
class ConnectionRequestCRUD:
    @staticmethod
    def get_received(db: Session, user_id: str) -> List[models.ConnectionRequest]:
        return (
            db.query(models.ConnectionRequest)
            .filter(models.ConnectionRequest.to_user_id == user_id)
            .order_by(models.ConnectionRequest.created_at.desc())
            .all()
        )

    @staticmethod
    def get_sent(db: Session, user_id: str) -> List[models.ConnectionRequest]:
        return (
            db.query(models.ConnectionRequest)
            .filter(models.ConnectionRequest.from_user_id == user_id)
            .order_by(models.ConnectionRequest.created_at.desc())
            .all()
        )

    @staticmethod
    def get_by_id(db: Session, conn_id: str) -> Optional[models.ConnectionRequest]:
        return db.query(models.ConnectionRequest).filter(models.ConnectionRequest.id == conn_id).first()

    @staticmethod
    def create(db: Session, from_user_id: str, data: dict) -> models.ConnectionRequest:
        conn = models.ConnectionRequest(from_user_id=from_user_id, **data)
        db.add(conn)
        db.commit()
        db.refresh(conn)
        return conn

    @staticmethod
    def update(db: Session, conn: models.ConnectionRequest, data: dict) -> models.ConnectionRequest:
        for k, v in data.items():
            setattr(conn, k, v)
        db.commit()
        db.refresh(conn)
        return conn


# ════════════════════════════════════════
#  PUBLIC TOURS (architectural-canvas contract)
#
#  Maps published Trip rows onto the public tour shape. A Trip is
#  publicly visible once it's out of "draft" status and its
#  trip_metadata.visibility isn't explicitly "private".
# ════════════════════════════════════════
_PLACEHOLDER_IMAGE = (
    "data:image/svg+xml,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' width='800' height='600'%3E"
    "%3Crect width='800' height='600' fill='%23444444'/%3E%3C/svg%3E"
)


def _parse_trip_metadata(trip: models.Trip) -> dict:
    if not trip.trip_metadata:
        return {}
    try:
        return json.loads(trip.trip_metadata)
    except (ValueError, TypeError):
        return {}


# Statuses that must never surface on the public trips site. Anything not in a
# live/sellable state (draft, archived, cancelled, deactivated) is hidden — the
# public listing previously only filtered out DRAFT, which let old archived
# imports leak onto the site.
_NON_PUBLIC_TRIP_STATUSES = {"draft", "daft", "archived", "cancelled", "deactivated"}


def _is_public_trip(trip: models.Trip, metadata: dict) -> bool:
    raw = getattr(trip.status, "value", str(trip.status or "")).strip().lower()
    if raw in _NON_PUBLIC_TRIP_STATUSES:
        return False
    return metadata.get("visibility", "public") != "private"


def _matches_site(metadata: dict, site: Optional[str]) -> bool:
    if not site:
        return True
    trip_type = (metadata.get("tripType") or "").lower()
    return trip_type in ("", "both", site.lower())


_HOURS_DURATION = re.compile(r"^\s*\d+(?:[.,]\d+)?\s*(?:h|hr|hrs|hour|hours)\.?\s*$", re.IGNORECASE)


def is_hours_duration(text) -> bool:
    """True for an hours value such as "4h", "8 h", "3.5 hours"."""
    return isinstance(text, str) and bool(_HOURS_DURATION.match(text))


def trip_duration_fields(trip: models.Trip, metadata: Optional[dict] = None) -> tuple:
    """(duration_days, duration) for the public payloads (client feedback 05/12
    #22/#23, contract C6). City tours (tripType "tour") keep their stored values.
    For trips:

    - ``duration_days`` falls back to the number of itinerary days (the
      programme) when the stored value is null / 0 — and also when a trip still
      carries the city-tour defaults (an hours text with 1 day) while its
      programme has more days;
    - an hours ``duration`` text ("4h" / "8h", imported tour defaults) becomes
      "N days" when the trip lasts more than one day."""
    days = trip.duration_days
    text = trip.duration
    metadata = metadata if metadata is not None else _parse_trip_metadata(trip)
    if str(metadata.get("tripType") or "").strip().lower() == "tour":
        return days, text
    itinerary_days = len(getattr(trip, "itineraries", None) or [])
    hours_text = is_hours_duration(text)
    if not days or days <= 0:
        if itinerary_days:
            days = itinerary_days
    elif hours_text and days <= 1 and itinerary_days > 1:
        days = itinerary_days
    if hours_text and days and days > 1:
        text = f"{days} days"
    return days, text


def _trip_meta_rows(trip: models.Trip, duration_fields: Optional[tuple] = None) -> list:
    rows = []
    duration_days, duration = duration_fields if duration_fields is not None else (trip.duration_days, trip.duration)
    if duration:
        rows.append({
            "label": "Duration",
            "value": duration,
        })
    elif duration_days:
        rows.append({
            "label": "Duration",
            "value": f"{duration_days} Day" + ("s" if duration_days != 1 else ""),
        })
    if trip.min_pax or trip.max_pax:
        value = f"{trip.min_pax}–{trip.max_pax}" if trip.min_pax and trip.max_pax else str(trip.min_pax or trip.max_pax)
        rows.append({"label": "Group size", "value": value})
    if trip.category:
        rows.append({"label": "Category", "value": trip.category})
    if trip.customizable is not None:
        rows.append({
            "label": "Customizable",
            "value": "Yes" if trip.customizable else "No"
        })
    return rows


def _trip_description(trip: models.Trip, metadata: dict) -> list:
    paragraphs = []
    about = metadata.get("about") or trip.description
    if about:
        paragraphs.append(about)
    for para in metadata.get("customParagraphs") or []:
        para = para or {}
        title = (para.get("title") or "").strip()
        content = para.get("content")
        if content:
            paragraphs.append(f"{title}\n\n{content}" if title else content)
    return paragraphs


def _trip_destination_record(db: Optional[Session], trip: models.Trip) -> Optional["models.Destination"]:
    if db is None:
        return None
    if trip.destination_id:
        dest = db.query(models.Destination).filter(models.Destination.id == trip.destination_id).first()
        if dest:
            return dest
    if not trip.destination:
        return None
    return (
        db.query(models.Destination)
        .filter(func.lower(models.Destination.name) == trip.destination.lower())
        .first()
    )


def _tours_destination_slug(db: Optional[Session], trip: models.Trip, dest_record=None) -> Optional[str]:
    """Slug of the destination the trip is linked to (trips.destination_id ->
    destinations.slug) when it is a Tours city (destination_type 'tours' or
    'both'; NULL counts as the column default 'tours'), else None. Lets the
    Tours site attach a tour to its city without matching names (audit 30/11 B4)."""
    if db is None or not trip.destination_id:
        return None
    dest = dest_record if dest_record is not None and dest_record.id == trip.destination_id else (
        db.query(models.Destination).filter(models.Destination.id == trip.destination_id).first()
    )
    if dest is None or not dest.slug:
        return None
    dest_type = (dest.destination_type or "tours").strip().lower()
    return dest.slug if dest_type in ("tours", "both") else None


def _trip_country(db: Optional[Session], trip: models.Trip) -> Optional[str]:
    dest = _trip_destination_record(db, trip)
    return dest.country if dest else None


def _trip_continent(db: Optional[Session], trip: models.Trip) -> Optional[str]:
    dest = _trip_destination_record(db, trip)
    return dest.region if dest else None


def region_code(continent: Optional[str]) -> str:
    """Language-independent region of a trip for the website's map filters
    (QA 12/12 #5): "europe" | "americas" | "asia-me" | "other". Read from the
    stored (English) destination region before any translation — the map used
    to match the translated label ("América", "Amérique", "européenne") and
    counted different numbers per language."""
    text = (continent or "").strip().lower()
    if "europ" in text or "mediterran" in text:
        return "europe"
    if "americ" in text:
        return "americas"
    if any(k in text for k in ("asia", "oceania", "africa", "middle east")):
        return "asia-me"
    return "other"


def _trip_city(db: Optional[Session], trip: models.Trip) -> str:
    if trip.destination:
        return trip.destination
    dest = _trip_destination_record(db, trip)
    if dest and dest.name:
        return dest.name
    return trip.title or ""


def _ensure_trip_slug(db: Optional[Session], trip: models.Trip) -> str:
    """Trips saved without a slug used to get a throwaway one regenerated from the
    title on every request — two trips with similar titles could collide, which made
    slug-keyed lookups (map pins, trip detail routing) resolve to the wrong trip.
    This assigns a real unique slug once and persists it, so it's stable everywhere."""
    if trip.slug:
        return trip.slug
    base = re.sub(r'[^a-z0-9]+', '-', (trip.title or "trip").lower()).strip('-') or str(trip.id)
    if db is None:
        return base
    candidate = base
    n = 2
    while db.query(models.Trip).filter(models.Trip.slug == candidate, models.Trip.id != trip.id).first():
        candidate = f"{base}-{n}"
        n += 1
    trip.slug = candidate
    db.commit()
    db.refresh(trip)
    return trip.slug


def _status_key(trip: models.Trip) -> str:
    return str(getattr(trip.status, "value", trip.status or "")).strip().lower()


def _date_str(value) -> Optional[str]:
    if not value:
        return None
    try:
        return value.date().isoformat() if hasattr(value, "date") else str(value)[:10]
    except Exception:  # noqa: BLE001
        return None


def trip_type_of(trip: models.Trip, metadata: Optional[dict] = None, departures: Optional[list] = None) -> str:
    """The client's trip type (Nov 2026), used by the site everywhere:

    - "catalogue": the admin chose "Catalogue — no dates" (trip_metadata.tripOffered),
      or the trip has no dates at all. Catalogue trips never show dates.
    - "past": an Open trip whose dates have all passed (or whose status is PAST —
      the scheduled job in mark_past_trips() sets it automatically).
    - "open": has at least one departure/end date today or later.
    """
    metadata = metadata if metadata is not None else _parse_trip_metadata(trip)
    if str(metadata.get("tripOffered") or "").strip().lower() == "catalogue":
        return "catalogue"
    if _status_key(trip) in ("past", "completed"):
        return "past"
    deps = departures if departures is not None else _trip_departures(trip)
    ends = []
    for d in deps or []:
        end = d.get("returnDate") or d.get("date")
        if end:
            ends.append(str(end)[:10])
    for value in (trip.end_date, trip.start_date):
        ds = _date_str(value)
        if ds:
            ends.append(ds)
            break
    if not ends:
        return "catalogue"
    today = datetime.now(timezone.utc).date().isoformat()
    return "open" if max(ends) >= today else "past"


# Photo framing (client feedback 05/12 #24, contract C2): galleryItems[].frame =
# {x, y: focal point in % (0..100), zoom: 1..3, fit: "cover" | "contain"}.
_DEFAULT_IMAGE_FRAME = {"x": 50.0, "y": 50.0, "zoom": 1.0, "fit": "cover"}
_IMAGE_FRAME_FITS = ("cover", "contain")


def _frame_number(raw, default: float, low: float, high: float) -> float:
    if isinstance(raw, bool):
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if math.isnan(value) or math.isinf(value):
        return default
    return round(min(max(value, low), high), 2)


def sanitize_image_frame(raw) -> Optional[dict]:
    """Clamped frame, or None when missing / invalid / the default framing."""
    if not isinstance(raw, dict):
        return None
    fit = str(raw.get("fit") or "").strip().lower()
    frame = {
        "x": _frame_number(raw.get("x"), 50.0, 0.0, 100.0),
        "y": _frame_number(raw.get("y"), 50.0, 0.0, 100.0),
        "zoom": _frame_number(raw.get("zoom"), 1.0, 1.0, 3.0),
        "fit": fit if fit in _IMAGE_FRAME_FITS else "cover",
    }
    return None if frame == _DEFAULT_IMAGE_FRAME else frame


def hero_image_frame(hero_image: Optional[str], gallery_items: list) -> Optional[dict]:
    """Frame of the gallery item shown as the hero (url == heroImage), else of
    the first gallery item (the cover), else None."""
    for g in gallery_items:
        if hero_image and g.get("url") == hero_image:
            return g.get("frame")
    return gallery_items[0].get("frame") if gallery_items else None


def _gallery_items(trip: models.Trip, metadata: dict) -> list:
    """Gallery photos in the admin's order with caption / alt / linked itinerary
    day / framing (trip wizard → Photos). Falls back to the plain ``gallery``
    URL list. ``frame`` is only present when it differs from the default."""
    items = []
    seen = set()
    raw = metadata.get("galleryItems")
    if isinstance(raw, list) and raw:
        for g in raw:
            if not isinstance(g, dict):
                continue
            url = str(g.get("url") or "").strip()
            if not url or url in seen:
                continue
            seen.add(url)
            day = g.get("day")
            try:
                day = int(day) if day is not None and str(day).strip() != "" else None
            except (TypeError, ValueError):
                day = None
            entry = {
                "url": url,
                "caption": (str(g.get("caption") or "").strip() or None),
                "alt": (str(g.get("alt") or "").strip() or None),
                "day": day if day is not None and day >= 0 else None,
            }
            frame = sanitize_image_frame(g.get("frame"))
            if frame:
                entry["frame"] = frame
            items.append(entry)
    if not items:
        for url in metadata.get("gallery") or []:
            url = str(url or "").strip()
            if url and url not in seen:
                seen.add(url)
                items.append({"url": url, "caption": None, "alt": None, "day": None})
    if not items and trip.cover_image:
        items.append({"url": trip.cover_image, "caption": None, "alt": None, "day": None})
    return items


def program_pdf_for(metadata: dict, lang: Optional[str] = None) -> Optional[str]:
    """Uploaded programme PDF for a language (en/es/fr), else English, else legacy."""
    pdfs = metadata.get("programPdfs") if isinstance(metadata.get("programPdfs"), dict) else {}
    code = (lang or "en").strip().lower()[:2]
    # Same order as trip-service _resolve_download: visitor's language, English,
    # the legacy single upload, then any other language.
    for url in (pdfs.get(code), pdfs.get("en"), metadata.get("programPdf"), pdfs.get("es"), pdfs.get("fr")):
        url = str(url or "").strip()
        if url:
            return url
    return None


# Client feedback 23/11 §3.1 (audit 30/11 B5): per-language texts of a tour live
# in trip_metadata.translations[<lang>] ({title, city, destination, description,
# highlights, source, ...}). `source` says where the text comes from:
#   "wp:<domain>"  original text imported from that legacy website
#                  (scripts/import_language_content.py)
#   "manual"       typed / reviewed by staff in the Admin translation modal
#   "mt"           machine translation: an Admin draft, never displayed
# An entry without `source` is legacy (possibly staff-written) and is displayed.
_STORED_TEXT_LANG = {
    "es": "es", "esp": "es", "spanish": "es",
    "fr": "fr", "fra": "fr", "french": "fr",
    "ca": "ca", "cat": "ca", "catalan": "ca",
    "pt": "pt", "port": "pt", "portuguese": "pt",
}


def is_tour_trip(trip: models.Trip) -> bool:
    """A Tours-site tour (trip_metadata.tripType == "tour"), not a Trips-site trip."""
    return str(_parse_trip_metadata(trip).get("tripType") or "").strip().lower() == "tour"


def is_displayable_translation(entry) -> bool:
    if not isinstance(entry, dict) or not entry:
        return False
    source = entry.get("source")
    if source is None or (isinstance(source, str) and not source.strip()):
        return True
    source = str(source).strip()
    return source.startswith("wp:") or source == "manual"


def stored_language_text(trip: models.Trip, lang: Optional[str], list_only: bool = False) -> Optional[dict]:
    """The displayable trip_metadata.translations entry for ``lang`` as public
    payload keys (title, city; plus description / highlights for the detail),
    or None when there is none (no entry, or only a machine-translation draft)."""
    key = _STORED_TEXT_LANG.get(str(lang or "").strip().lower())
    translations = _parse_trip_metadata(trip).get("translations")
    if not key or not isinstance(translations, dict):
        return None
    entry = translations.get(key)
    if not is_displayable_translation(entry):
        return None
    out = {}
    title = str(entry.get("title") or "").strip()
    if title:
        out["title"] = title
    city = str(entry.get("city") or entry.get("destination") or "").strip()
    if city:
        out["city"] = city
    if list_only:
        return out or None
    desc = entry.get("description")
    if isinstance(desc, list):
        paragraphs = [str(d).strip() for d in desc if str(d or "").strip()]
    else:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", str(desc or "")) if p.strip()]
    if paragraphs:
        out["description"] = paragraphs
        # The English "About" rich text must not show next to this language's text.
        out["descriptionHtml"] = None
    highlights = entry.get("highlights")
    if isinstance(highlights, list):
        highlights = [str(h).strip() for h in highlights if str(h or "").strip()]
        if highlights:
            out["highlights"] = highlights
    return out or None


def strip_catalogue_dates(item: dict) -> dict:
    """Catalogue trips never expose dates (client 02/11 #6) — also applied after
    the stored translation overlay, which may hold older dates."""
    if item.get("tripType") == "catalogue":
        item["dates"] = None
        item["month"] = None
        item["departureDate"] = None
        item["returnDate"] = None
        item["departures"] = []
        item["estimatedNextDate"] = None
        strip_catalogue_prices(item)
        # Free text announcing an edition ("NEXT EDITION MARCH 17-28 2027",
        # dated itinerary days…) — audit 30/11 B7, see utils/catalogue_dates.
        from .utils.catalogue_dates import strip_catalogue_text_dates
        strip_catalogue_text_dates(item)
    return item


# Catalogue trips are offered on request: never a date OR a price (platform
# tests 25/11 #1.3 — client decision: no price line at all, not even "On
# request"). The CTA becomes the enquiry ("Get my budget" popup on the site).
CATALOGUE_CTA_LABEL = "Get my budget"
_PRICE_TEXT = re.compile(
    r"(?:[€$£]\s?\d|\d[\d.,\s]*\s?(?:€|\$|£|\b(?:EUR|USD|GBP|CHF)\b)|\b(?:EUR|USD|GBP|CHF)\s?\d)",
    re.IGNORECASE,
)
_PRICE_HEADING = re.compile(r"^\W*(?:price|prices|precio|precios|prix|tarif)s?\b", re.IGNORECASE)
_PRICE_SUFFIX = re.compile(r"\s*[-–:]\s*(?:[€$£]\s?[\d.,]+|[\d.,]+\s?(?:€|EUR|USD|GBP))\s*$", re.IGNORECASE)


def has_price_text(value) -> bool:
    return bool(value) and bool(_PRICE_TEXT.search(str(value)))


def strip_catalogue_prices(item: dict) -> dict:
    """Remove every price / deposit detail from a public catalogue-trip payload
    (list item, detail, translated overlay, programme PDF input)."""
    item["price"] = None
    item["originalPrice"] = None
    item["clubPrice"] = None
    item["pricing_matrix"] = None
    item["bookingCtaLabel"] = CATALOGUE_CTA_LABEL
    # Structured booking options (booking wizard) carry prices and deposits:
    # a catalogue trip can't be booked online, so none are exposed.
    if "packages" in item:
        item["packages"] = []
    if "addonsDetailed" in item:
        item["addonsDetailed"] = []
    if isinstance(item.get("addons"), list):
        item["addons"] = [
            a for a in (_PRICE_SUFFIX.sub("", str(x)).strip() for x in item["addons"]) if a and not has_price_text(a)
        ]
    for key in ("bookingConditions", "cancellation"):
        if isinstance(item.get(key), list):
            item[key] = [line for line in item[key] if not has_price_text(line) and not _PRICE_HEADING.match(str(line))]
    if isinstance(item.get("hotels"), list):
        item["hotels"] = [{**h, "price": None} if isinstance(h, dict) else h for h in item["hotels"]]
    if isinstance(item.get("transport"), list):
        item["transport"] = [{**t, "price": None} if isinstance(t, dict) else t for t in item["transport"]]
    if isinstance(item.get("meta"), list):
        item["meta"] = [
            m for m in item["meta"]
            if not (isinstance(m, dict) and str(m.get("label") or "").strip().lower() in ("price", "original price", "regular price"))
        ]
    return item


def trip_to_public_list_item(trip: models.Trip, related_slugs: list, db: Optional[Session] = None) -> dict:
    metadata = _parse_trip_metadata(trip)
    gallery_items = _gallery_items(trip, metadata)
    gallery = [g["url"] for g in gallery_items]
    dates, month, departure_date, return_date = _trip_calendar_info(trip)
    slug = _ensure_trip_slug(db, trip)
    dest_record = _trip_destination_record(db, trip)
    status = _normalize_public_status(trip, return_date)
    # Real / reduced / club prices per the admin's "Published price" (C1).
    price_fields = trip_price_fields(trip, metadata)
    price = price_fields["price"]
    duration_days, duration = trip_duration_fields(trip, metadata)
    hero_image = trip.cover_image or (gallery[0] if gallery else _PLACEHOLDER_IMAGE)
    meta_is_bookable = metadata.get("is_bookable")
    if meta_is_bookable is not None:
        is_bookable = bool(meta_is_bookable)
    elif hasattr(trip, "is_bookable") and trip.is_bookable is not None:
        is_bookable = bool(trip.is_bookable)
    elif dest_record and hasattr(dest_record, "is_bookable") and dest_record.is_bookable is not None:
        is_bookable = bool(dest_record.is_bookable)
    else:
        is_bookable = True

    from .pricing_matrix import lookup_pricing
    city_name = _trip_city(db, trip)
    country_name = _trip_country(db, trip)
    pricing_info = lookup_pricing(city_name, country_name)
    vat_rate = pricing_info["vat_rate"]
    operating_days = metadata.get("operating_days") or []

    lead_days = trip_booking_policy(metadata, db).get("bookingLeadDays")
    departures = _with_closing_dates(_trip_departures(trip), lead_days)
    trip_type = trip_type_of(trip, metadata, departures)
    if trip_type == "past":
        status = "Past"
    elif trip_type == "catalogue" and status == "Past":
        status = "Open"

    # Places the itinerary visits (day titles + overnight cities, hotels) so the
    # Trips site searcher can match a city ("Kyoto") to the trips that go there.
    search_bits = []
    for it in getattr(trip, "itineraries", None) or []:
        search_bits += [it.title or "", it.overnight_city or ""]
    for h in metadata.get("hotels") or []:
        if isinstance(h, dict):
            search_bits += [str(h.get("title") or ""), str(h.get("location") or "")]
        elif h:
            search_bits.append(str(h))
    search_text = " ".join(b.strip() for b in search_bits if b and b.strip())[:1500] or None
    continent = _trip_continent(db, trip)

    # SEO Phase 1: sitemap <lastmod> (last change of the trip itself).
    changed = getattr(trip, "updated_at", None) or getattr(trip, "created_at", None)
    return strip_catalogue_dates({
        "slug": slug,
        "updatedAt": changed.isoformat() if changed else None,
        "tripType": trip_type,
        "searchText": search_text,
        "title": trip.title,
        "city": city_name,
        "country": country_name,
        "continent": continent,
        "regionCode": region_code(continent),
        "lat": dest_record.latitude if dest_record else None,
        "lng": dest_record.longitude if dest_record else None,
        "destinationSlug": _tours_destination_slug(db, trip, dest_record),
        "heroImage": hero_image,
        "heroImageFrame": hero_image_frame(hero_image, gallery_items),
        "gallery": gallery,
        "meta": _trip_meta_rows(trip, (duration_days, duration)),
        "relatedSlugs": related_slugs,
        "departures": departures,
        "estimatedNextDate": _estimated_next_date(metadata),
        "status": status,
        "bookingCtaLabel": _booking_cta_label(metadata, status, price),
        **price_fields,
        "dates": dates,
        "month": month,
        "departureDate": departure_date,
        "returnDate": return_date,
        "duration_days": duration_days,
        "duration": duration,
        "min_pax": trip.min_pax,
        "max_pax": trip.max_pax,
        "customizable": trip.customizable,
        "bookingLeadDays": lead_days,
        "is_bookable": is_bookable,
        "vat_rate": vat_rate,
        "pricing_matrix": pricing_info["tiers"],
        "operating_days": operating_days,
    })


def _normalize_public_status(trip: models.Trip, return_date: Optional[str] = None) -> str:
    raw = getattr(trip.status, "value", str(trip.status or "")).strip().lower()
    if raw in ("past", "deactive", "deactivated", "inactive", "completed", "archived", "draft", "daft"):
        return "Past"
    if raw in ("full",):
        return "Full"
    if raw in ("sold out", "cancelled", "closed"):
        return "Sold out"

    today_str = datetime.now(timezone.utc).date().isoformat()

    # Check the return_date passed in (from _trip_calendar_info — the next upcoming departure)
    if return_date:
        try:
            if str(return_date)[:10] < today_str:
                return "Past"
        except Exception:
            pass

    # Check the trip's own end_date field
    if trip.end_date:
        try:
            if trip.end_date.strftime("%Y-%m-%d") < today_str:
                return "Past"
            # A deliberately-set *future* end_date means an upcoming edition is
            # planned; prior departures already being in the past must not drag
            # the trip back to "Past" below.
            return "Open"
        except Exception:
            pass

    # Check all tour departures (mirrors the admin portal's getEffectiveTripStatus date logic):
    # If there ARE tours scheduled, and ALL of their return dates have passed → Past.
    # If some future tours still exist → check if they are full or open.
    tours_with_dates = [
        t for t in trip.tours
        if t.departure_date and getattr(t, "status", None) not in ("cancelled",)
    ]
    if tours_with_dates:
        future_tours = [
            t for t in tours_with_dates
            if (t.return_date or t.departure_date).strftime("%Y-%m-%d") >= today_str
        ]
        if not future_tours:
            # All departures are in the past
            return "Past"
        # Check if all upcoming tours have reached maximum traveller capacity
        if all((t.available_slots or 0) > 0 and (t.booked_slots or 0) >= (t.available_slots or 0) for t in future_tours):
            return "Full"

    # Check trip start_date as fallback
    if trip.start_date and not trip.end_date:
        try:
            if trip.start_date.strftime("%Y-%m-%d") < today_str:
                return "Past"
        except Exception:
            pass

    # Check trip_metadata dates and departures
    metadata = _parse_trip_metadata(trip)
    if metadata and not tours_with_dates:
        try:
            end_date_str = None
            if metadata.get("return_date"):
                end_date_str = str(metadata["return_date"])[:10]
            elif metadata.get("departure_date"):
                end_date_str = str(metadata["departure_date"])[:10]
            else:
                import re as _re
                text = f"{metadata.get('return_time_text') or ''} {metadata.get('departure_text') or ''}"
                years = [int(y) for y in _re.findall(r"\b(20\d{2})\b", text)]
                if years and max(years) < datetime.now(timezone.utc).year:
                    end_date_str = f"{max(years)}-12-31"
            if end_date_str and end_date_str[:10] < today_str:
                return "Past"
        except Exception:
            pass

    # Check metadata departures for capacity
    meta_departures = metadata.get("departures") or []
    if meta_departures:
        future_meta = [
            d for d in meta_departures
            if isinstance(d, dict) and d.get("date") and str(d["date"])[:10] >= today_str
        ]
        if future_meta and all(
            (d.get("capacity") or 0) > 0 and (d.get("booked") or 0) >= (d.get("capacity") or 0)
            for d in future_meta
        ):
            return "Full"

    # Check trip max_pax if specified and total booked
    if trip.max_pax and trip.max_pax > 0:
        total_booked = sum(t.booked_slots or 0 for t in trip.tours)
        if total_booked >= trip.max_pax:
            return "Full"

    if raw in ("upcoming", "active", "open"):
        return "Open"
    return "Open"


def _booking_cta_label(metadata: dict, status: str, price: Optional[str]) -> Optional[str]:
    """WordPress-imported trips carry an explicit metadata.ctaLabel from their
    original checkout-widget presence — always honor that first. Trips created in
    the Create Trip wizard never set it, so without a fallback they always showed
    the generic "GET MY BUDGET" copy regardless of price or date. Derive it instead:
    a priced, still-open trip is bookable now; a trip whose dates have passed can
    only be booked for a future departure, not "now"."""
    explicit = metadata.get("ctaLabel")
    if explicit:
        return explicit
    if status in ("Completed", "Past"):
        return "Book This Tour"
    if status == "Full":
        return "Tour Full"
    if price:
        return "Book Now"
    return None


_PUBLIC_STATUS_MAP = {
    models.TripStatus.UPCOMING: "Open",
    models.TripStatus.ACTIVE: "Open",
    models.TripStatus.DRAFT: "Past",
    models.TripStatus.PAST: "Past",
    models.TripStatus.ARCHIVED: "Past",
    models.TripStatus.CANCELLED: "Sold out",
}



def _split_lines(text) -> list:
    if not text:
        return []
    return [line.strip() for line in text.splitlines() if line.strip()]


def _metadata_string_list(items) -> list:
    """trip_metadata list fields come from A-T-T's trip builder, which stores rich
    objects (e.g. addons: {name, price, description, ...}) rather than plain strings —
    normalize either shape into display strings."""
    if not items:
        return []
    out = []
    for item in items:
        if isinstance(item, str):
            if item.strip():
                out.append(item.strip())
        elif isinstance(item, dict):
            # ItemList (highlights/hotels/included/notIncluded) uses {id, label};
            # AddonRow/PackageForm use {name, price, description, ...}.
            name = item.get("label") or item.get("name") or item.get("title")
            price = item.get("price")
            description = item.get("description")
            parts = [p for p in [name, f"€ {price}" if price else None] if p]
            label = " - ".join(parts) if parts else None
            if label and description:
                out.append(f"{label}: {description}")
            elif label:
                out.append(label)
            elif description:
                out.append(str(description))
    return out


def _wizard_package_prices(metadata: dict) -> List[float]:
    """Step 3 of the trip wizard (packages) only ever writes to trip_metadata — it never
    creates real TripPackage rows — so that's the actual source of truth for price today."""
    prices = []
    for pkg in metadata.get("packages") or []:
        raw = (pkg or {}).get("fullPrice")
        try:
            if raw not in (None, ""):
                prices.append(float(raw))
        except (TypeError, ValueError):
            continue
    return prices


def _trip_description(trip: models.Trip, metadata: dict) -> list:
    desc = trip.description or metadata.get("description") or ""
    if isinstance(desc, list):
        return [str(d).strip() for d in desc if d]
    return _split_lines(str(desc)) or ([str(desc)] if desc else [])


def _trip_price_value(trip: models.Trip, metadata: dict) -> Optional[float]:
    """The "real price" from: lowest TripPackage row price, else lowest wizard
    package fullPrice."""
    prices = [p.price for p in trip.packages if p.price is not None] or _wizard_package_prices(metadata)
    return min(prices) if prices else None


def _format_price(value: Optional[float]) -> Optional[str]:
    return f"€ {value:,.0f}" if value is not None else None


def _trip_price(trip: models.Trip, metadata: dict) -> Optional[str]:
    return _format_price(_trip_price_value(trip, metadata))


def _to_float(raw) -> Optional[float]:
    try:
        return float(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        return None


# Published price (client feedback 05/12 #2/#4, contract C1): the trip wizard
# stores per package `fullPrice` (the real price) and optional `reducedPrice` /
# `clubPrice`, and trip_metadata.priceDisplay = which of them the sites show.
PRICE_DISPLAY_MODES = ("real", "reduced", "club", "all")


def price_display_mode(metadata: dict) -> str:
    raw = str((metadata or {}).get("priceDisplay") or "").strip().lower()
    return raw if raw in PRICE_DISPLAY_MODES else "real"


def _positive_price(raw) -> Optional[float]:
    value = _to_float(raw)
    if value is None or math.isnan(value) or math.isinf(value) or value <= 0:
        return None
    return value


def package_reduced_price(pkg: dict) -> Optional[float]:
    """The package's reducedPrice when it is a real reduction of its fullPrice."""
    if not isinstance(pkg, dict):
        return None
    full = _positive_price(pkg.get("fullPrice"))
    reduced = _positive_price(pkg.get("reducedPrice"))
    if full is None or reduced is None or reduced >= full:
        return None
    return reduced


def trip_price_fields(trip: models.Trip, metadata: dict) -> dict:
    """``price`` / ``originalPrice`` / ``clubPrice`` (formatted "€ 2,650") and
    ``priceDisplay`` for the public list item and detail.

    real    -> price = real
    reduced -> price = reduced ?? real, originalPrice = real when reduced
    club    -> price = real, clubPrice = club
    all     -> price = reduced ?? real, originalPrice = real when reduced, clubPrice = club
    """
    mode = price_display_mode(metadata)
    real = _trip_price_value(trip, metadata)
    packages = [p for p in ((metadata or {}).get("packages") or []) if isinstance(p, dict)]
    reduced = min((r for r in (package_reduced_price(p) for p in packages) if r is not None), default=None)
    if reduced is not None and real is not None and reduced >= real:
        reduced = None  # never strike through a lower "original" price
    club = min((c for c in (_positive_price(p.get("clubPrice")) for p in packages) if c is not None), default=None)
    show_reduced = mode in ("reduced", "all") and reduced is not None
    return {
        "price": _format_price(reduced if show_reduced else real),
        "originalPrice": _format_price(real) if show_reduced else None,
        "clubPrice": _format_price(club) if mode in ("club", "all") else None,
        "priceDisplay": mode,
    }


def _to_int(raw) -> Optional[int]:
    try:
        return int(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _wizard_packages_detailed(metadata: dict) -> List[dict]:
    """Structured packages for the public booking wizard's "Select Package" step —
    reads the same trip_metadata.packages the operator's Create Trip wizard writes
    (PackageForm), which _wizard_package_prices only reduces to bare prices.

    When the published price is the reduced one (priceDisplay "reduced" / "all")
    a package with a valid reducedPrice is sold at that price (``price``), its
    fullPrice kept as ``originalPrice`` — the same price the site shows, also
    charged by POST /public/bookings (find_metadata_package). Club prices are
    display-only, never charged automatically (contract C1)."""
    out = []
    sell_reduced = price_display_mode(metadata) in ("reduced", "all")
    for pkg in metadata.get("packages") or []:
        pkg = pkg or {}
        if not isinstance(pkg, dict):
            continue
        name = pkg.get("name")
        price = _to_float(pkg.get("fullPrice"))
        if not name or price is None:
            continue
        reduced = package_reduced_price(pkg) if sell_reduced else None
        entry = {
            "id": pkg.get("id") or f"pkg-{len(out)}",
            "name": name,
            "price": reduced if reduced is not None else price,
            "currency": pkg.get("currency") or "EUR",
            "type": pkg.get("type"),
            "min_pax": _to_int(pkg.get("min_pax")),
            "max_pax": _to_int(pkg.get("max_pax")),
            "description": pkg.get("description"),
            "depositAmount": _to_float(pkg.get("depositAmount")),
            "installmentCount": _to_int(pkg.get("installmentCount")),
        }
        if reduced is not None:
            entry["originalPrice"] = price
        out.append(entry)
    return out


def _wizard_packages_detailed_or_fallback(trip: models.Trip, metadata: dict) -> List[dict]:
    detailed = _wizard_packages_detailed(metadata)
    if detailed:
        return detailed
    # Legacy trips that used the old real-TripPackage-row flow instead of
    # trip_metadata — currency/deposit/installment now live on the row too.
    return [
        {
            "id": p.id,
            "name": p.name,
            "price": p.price,
            "currency": p.currency or "USD",
            "type": p.type.value if hasattr(p.type, "value") else p.type,
            "min_pax": p.min_pax,
            "max_pax": p.max_pax,
            "description": p.description,
            "depositAmount": p.deposit_amount,
            "installmentCount": p.installment_count,
        }
        for p in trip.packages
        if p.price is not None
    ]


def _trip_tasks_detailed_or_fallback(trip: models.Trip, metadata: dict) -> List[dict]:
    """Participant Tasks now write to the real ParticipantTask table (Create Trip
    wizard's Step 3, TripTasksSection) — prefer that over trip_metadata.tasks, which
    is only ever populated by the separate Step 5 checkout-task builder and was
    silently orphaning real tasks from the public API."""
    if trip.tasks:
        return [
            {
                "id": t.id,
                "title": t.title,
                "description": t.description,
                "is_mandatory": t.is_mandatory,
            }
            for t in trip.tasks
        ]
    return metadata.get("tasks") or []


def _wizard_addons_detailed(metadata: dict) -> List[dict]:
    """Structured add-ons for the public booking wizard's "Select Add-ons" step —
    reads trip_metadata.addons (AddonRow), which _metadata_string_list only
    flattens into a display string."""
    out = []
    for addon in metadata.get("addons") or []:
        if isinstance(addon, str):
            if addon.strip():
                out.append({
                    "id": f"addon-{len(out)}",
                    "name": addon.strip(),
                    "price": 0.0,
                    "currency": "EUR",
                    "description": None,
                    "depositAmount": None,
                    "installmentCount": None,
                    "limit": None,
                })
            continue
        if not isinstance(addon, dict):
            continue
        if addon.get("enabled") is False:
            continue
        name = addon.get("name")
        price = _to_float(addon.get("price"))
        if not name or price is None:
            continue
        out.append({
            "id": addon.get("id") or f"addon-{len(out)}",
            "name": name,
            "price": price,
            "currency": addon.get("currency") or "EUR",
            "description": addon.get("description"),
            "depositAmount": _to_float(addon.get("depositAmount")),
            "installmentCount": _to_int(addon.get("installmentCount")),
            "limit": _to_int(addon.get("limit")),
        })
    return out


def find_metadata_package(trip: models.Trip, metadata: dict, package_id: Optional[str]) -> Optional[dict]:
    if not package_id:
        return None
    for pkg in _wizard_packages_detailed_or_fallback(trip, metadata):
        if pkg["id"] == package_id:
            return pkg
    return None


def get_or_create_package_row(db: Session, trip: models.Trip, package: dict) -> models.TripPackage:
    """Lazily sync a trip_metadata package into a real TripPackage row the first
    time it's actually booked, purely so Booking.package_id (and the existing
    booking.package.name admin display path) keep working without requiring the
    operator wizard to write real DB rows up front — mirrors _get_or_create_tour
    in public_bookings.py.

    The row records the package's real price (``originalPrice`` when the
    package is sold at its reduced price): TripPackage rows feed the trip's
    "real price" (_trip_price_value), which a reduced booking must not lower.
    The amount charged is computed from ``package["price"]``, not from the row."""
    real_price = package.get("originalPrice") if package.get("originalPrice") is not None else package["price"]
    for existing in trip.packages:
        if existing.name == package["name"] and existing.price == real_price:
            return existing
    pkg_type = package.get("type")
    row = models.TripPackage(
        trip_id=trip.id,
        name=package["name"],
        price=real_price,
        type=models.PackageType(pkg_type) if pkg_type in ("Shared", "Private") else models.PackageType.SHARED,
        min_pax=package.get("min_pax"),
        max_pax=package.get("max_pax"),
        description=package.get("description"),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _trip_dates(trip: models.Trip) -> Optional[str]:
    if trip.start_date and trip.end_date:
        return f"{trip.start_date.strftime('%d %b %Y')} - {trip.end_date.strftime('%d %b %Y')}"
    if trip.start_date:
        return trip.start_date.strftime("%d %b %Y")
    return None


def _trip_calendar_info(trip: models.Trip) -> tuple:
    """(dates_display, month, departure_iso, return_iso) for the trip's soonest
    real bookable departure — a Tour row (Inventory > Tours / CRM "Manage
    Calendar"), the same record that powers the public site's booking date
    picker. This is the actual scheduled calendar, so it takes priority over
    the wizard's manually-entered start_date/end_date range, which is only
    ever a marketing placeholder used before any real departure has been
    scheduled. `month` has no equivalent in the manual range and is only ever
    populated when a real departure exists. departure_iso/return_iso are the
    raw dates behind `dates_display` (whichever source won), so the frontend's
    Departure/Arrival fields can be populated independently instead of having
    to string-parse the display range."""
    _now = datetime.now(timezone.utc)

    def _is_future(dt):
        if dt is None:
            return False
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)) >= _now

    upcoming = sorted(
        (
            t for t in trip.tours
            if t.status in _BOOKABLE_TOUR_STATUSES
            and t.departure_date
            # a departure already in the past is not the "next" one — otherwise a
            # stale scheduled row with open slots keeps showing as the trip's date
            and _is_future(t.return_date or t.departure_date)
            and (t.available_slots or 0) - (t.booked_slots or 0) > 0
        ),
        key=lambda t: t.departure_date,
    )
    if upcoming:
        t = upcoming[0]
        start = t.departure_date
        dates = (
            f"{start.strftime('%d %b')} - {t.return_date.strftime('%d %b %Y')}"
            if t.return_date else start.strftime("%d %b %Y")
        )
        return (
            dates,
            start.strftime("%B"),
            start.isoformat(),
            t.return_date.isoformat() if t.return_date else None,
        )
    return (
        _trip_dates(trip),
        None,
        trip.start_date.isoformat() if trip.start_date else None,
        trip.end_date.isoformat() if trip.end_date else None,
    )


def _trip_program(trip: models.Trip) -> list:
    out = []
    for it in sorted(trip.itineraries, key=lambda i: i.day_number):
        try:
            images = json.loads(it.images) if it.images else []
        except (TypeError, ValueError):
            images = []
        # Imported days stored the start of the text as the title; recover the
        # real heading (client feedback 27/10 #2.4). scripts/fix_itinerary_text.py
        # writes the same fix to the rows.
        from .utils.itinerary_text import split_day_heading, tidy_spacing

        title, body, _ = split_day_heading(it.title, it.description or "")
        out.append({"date": f"Day {it.day_number}", "title": tidy_spacing(title), "body": tidy_spacing(body), "images": images})
    return out


def _trip_booking_conditions(trip: models.Trip, metadata: dict) -> list:
    # Real booking-conditions text (deposit schedule, payment deadlines, etc.), where it
    # exists, is always more informative than an auto-generated price restatement -- prefer
    # it. Only fall back to summarizing trip.packages when no real text was ever captured.
    real = _metadata_string_list(metadata.get("bookingConditions"))
    if real:
        return real
    conditions = [
        f"{p.name} ({p.type.value if hasattr(p.type, 'value') else p.type}): € {p.price:,.0f}"
        for p in trip.packages
        if p.price is not None
    ]
    if conditions:
        return conditions
    for pkg in metadata.get("packages") or []:
        pkg = pkg or {}
        name = pkg.get("name") or "Package"
        raw_price = pkg.get("fullPrice")
        try:
            price = float(raw_price) if raw_price not in (None, "") else None
        except (TypeError, ValueError):
            price = None
        if price is not None:
            conditions.append(f"{name} ({pkg.get('currency', 'EUR')}): {price:,.0f}")
        deposit = pkg.get("depositAmount")
        installments = pkg.get("installmentCount")
        if deposit and installments:
            conditions.append(f"{name}: deposit {pkg.get('currency', 'EUR')} {deposit} over {installments} payment(s)")
    return conditions


def _trip_hotels(trip: models.Trip) -> list:
    """Prefer real Resource rows (Inventory > Resource List, linked via trip_id) over the
    old trip_metadata.hotels JSON fallback. Resources have no image/location/price of
    their own, so they only ever populate the title."""
    hotels = []
    for r in trip.resources:
        if r.resource_type != "accommodation":
            continue
        bits = [r.name]
        if r.capacity:
            bits.append(f"{r.capacity} pax/room")
        if r.quantity and r.quantity > 1:
            bits.append(f"{r.quantity} rooms")
        hotels.append({"image": None, "title": " - ".join(bits), "location": None, "price": None, "rating": None})
    return hotels


def _metadata_hotel_list(items) -> list:
    """trip_metadata.hotels comes from A-T-T's HotelCard editor: {id, image, title,
    location, price, rating}. Older trips may still have the plain ItemList shape
    ({id, label}) or a bare string — normalize all of these into the structured
    public hotel shape."""
    if not items:
        return []
    out = []
    for item in items:
        if isinstance(item, str):
            if item.strip():
                out.append({"image": None, "title": item.strip(), "location": None, "price": None, "rating": None})
        elif isinstance(item, dict):
            title = item.get("title") or item.get("label") or item.get("name")
            if title:
                out.append({
                    "image": item.get("image") or None,
                    "title": title,
                    "location": item.get("location") or None,
                    "price": item.get("price") or None,
                    "rating": item.get("rating") or None,
                })
    return out


def _metadata_transport_list(items) -> list:
    """trip_metadata.transport comes from A-T-T's TransportList editor:
    [{id, mode, departureCity, price}], mode being one of FLIGHTS/TRAIN/CAR.
    Entries missing a mode or departure city are dropped — they're not usable
    on the public trip page's transport selector."""
    if not items:
        return []
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        mode = (item.get("mode") or "").strip()
        city = (item.get("departureCity") or "").strip()
        if not mode or not city:
            continue
        out.append({
            "mode": mode,
            "departureCity": city,
            "price": item.get("price") or None,
        })
    return out


_BOOKABLE_TOUR_STATUSES = {"scheduled", "confirmed"}


_MONTH_NUMBERS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}


def _estimated_next_date(metadata: dict) -> Optional[str]:
    """For trips with no real scheduled Tour row yet (no formal departure booked),
    estimate a rough next-occurrence date from trip_metadata.months[] -- a WordPress
    'this trip typically runs in X' marketing field, not a real booking date. Used
    only as a low-confidence fallback so such trips can still be chronologically
    sorted (e.g. in "More departures"), never presented as an actual bookable date."""
    months = metadata.get("months") or []
    if not months:
        return None
    today = datetime.now(timezone.utc).date()
    candidates = []
    for m in months:
        month_num = _MONTH_NUMBERS.get(str(m).strip().lower())
        if not month_num:
            continue
        year = today.year if month_num >= today.month else today.year + 1
        candidates.append(date(year, month_num, 1))
    return min(candidates).isoformat() if candidates else None


def _with_closing_dates(departures: list, lead_days) -> list:
    """QA 12/12 #4: each departure's last day of online booking (departure −
    lead days, app/booking_window.py — the booking endpoint's rule). A date, not
    an open/closed flag, so a cached payload never goes stale: the website
    compares it with today in Europe/Madrid."""
    from .booking_window import closes_on_iso

    for dep in departures:
        dep["bookingClosesOn"] = closes_on_iso(dep.get("date"), lead_days)
    return departures


def _trip_departures(trip: models.Trip) -> list:
    departures = []

    # Read real Tour DB rows. (trip_metadata.departures, from the Manage Tour >
    # Schedule editor, is merged in further below via `metadata`.)
    for t in trip.tours:
        if t.status not in _BOOKABLE_TOUR_STATUSES:
            continue
        if not t.departure_date:
            continue
        departure_date = t.departure_date
        if departure_date.tzinfo is None:
            departure_date = departure_date.replace(tzinfo=timezone.utc)
        remaining = max(0, (t.available_slots or 0) - (t.booked_slots or 0))
        departures.append({
            "tourId": t.id,
            "date": departure_date.date().isoformat(),
            "returnDate": t.return_date.date().isoformat() if t.return_date else None,
            "capacity": t.available_slots or 20,
            "booked": t.booked_slots or 0,
            "availableSlots": remaining,
        })

    metadata = _parse_trip_metadata(trip)
    meta_departures = metadata.get("departures") or []
    existing_dates = {d["date"] for d in departures}
    for md in meta_departures:
        if isinstance(md, dict) and md.get("date"):
            date_str = md.get("date")
            if date_str not in existing_dates:
                cap = md.get("capacity") or 20
                bk = md.get("booked") or 0
                rem = max(0, cap - bk)
                departures.append({
                    "date": date_str,
                    "capacity": cap,
                    "booked": bk,
                    "availableSlots": rem,
                })

    departures.sort(key=lambda d: d["date"])
    return departures



_DEFAULT_POST_BOOKING_TASKS = [
    {
        "id": "default-task-participant-info",
        "title": "Participant information",
        "subtitle": "Information collected after checkout",
        "dueText": "Right after checkout",
        "remindersText": "Auto-reminders active",
        "questions": [
            {
                "id": "q-passport-pic",
                "type": "file",
                "label": "Passport document picture",
                "required": True,
                "editable": True,
            }
        ],
    },
    {
        "id": "default-task-about-you",
        "title": "Tell us about you",
        "subtitle": "Information collected after checkout",
        "dueText": "Right after checkout",
        "remindersText": "Auto-reminders active",
        "questions": [
            {
                "id": "q-arch-relation",
                "type": "radio",
                "label": "What is your relation with architecture ?",
                "required": True,
                "editable": True,
                "options": [
                    "I am an active Architect",
                    "I am a retired Architect",
                    "I am an Architecture lover",
                ],
            },
            {
                "id": "q-itinerary-highlight",
                "type": "text",
                "label": "What is your highlight of the itinerary ?",
                "required": True,
                "editable": True,
            },
            {
                "id": "q-comfortable-english",
                "type": "radio",
                "label": "Are you confortable in english ?",
                "required": True,
                "editable": True,
                "options": [
                    "English is not a problem for me",
                    "I can understand english",
                    "Not at all",
                ],
            },
        ],
    },
    {
        "id": "default-task-health",
        "title": "Tell us about your health",
        "subtitle": "Information collected after checkout",
        "dueText": "Right after checkout",
        "remindersText": "Auto-reminders active",
        "questions": [
            {
                "id": "q-mobility-diff",
                "type": "text",
                "label": "Do you have mobility difficulties ?",
                "required": True,
                "editable": True,
            },
            {
                "id": "q-dietary-rest",
                "type": "text",
                "label": "Do you have any dietary restrictions ?",
                "required": True,
                "editable": True,
            },
            {
                "id": "q-health-prob",
                "type": "text",
                "label": "Do you have any health problems ?",
                "required": True,
                "editable": True,
            },
            {
                "id": "q-emergency-contact",
                "type": "text",
                "label": "Do you want to share an emergency contact ?",
                "required": True,
                "editable": True,
            },
        ],
    },
]

def trip_to_public_detail(trip: models.Trip, related_slugs: list, db: Optional[Session] = None) -> dict:
    metadata = _parse_trip_metadata(trip)
    item = trip_to_public_list_item(trip, related_slugs, db)
    item["description"] = _trip_description(trip, metadata)
    item["sourceUrl"] = None
    item.update(trip_price_fields(trip, metadata))
    # Programme-based day count / no hours text on trips (contract C6).
    duration_days, duration = trip_duration_fields(trip, metadata)
    item["duration_days"] = duration_days
    item["duration"] = duration if duration else (f"{duration_days} day" + ("s" if duration_days != 1 else "") if duration_days else None)
    item["status"] = _normalize_public_status(trip, item.get("returnDate"))
    if item.get("tripType") == "past":
        item["status"] = "Past"
    elif item.get("tripType") == "catalogue" and item["status"] == "Past":
        item["status"] = "Open"
    item["bookingCtaLabel"] = _booking_cta_label(metadata, item["status"], item["price"])
    item["program"] = _trip_program(trip)
    item["highlights"] = _metadata_string_list(metadata.get("highlights"))
    item["hotels"] = _metadata_hotel_list(metadata.get("hotels")) or _trip_hotels(trip)
    item["transport"] = _metadata_transport_list(metadata.get("transport"))
    item["bookingConditions"] = _trip_booking_conditions(trip, metadata)
    item["cancellation"] = _metadata_string_list(metadata.get("cancellation"))
    # Prefer the rich trip_metadata items (which carry each item's description, e.g.
    # "Airport transfer: Complimentary pickup") over the flat includes/excludes text
    # columns, which only ever hold titles — the flat columns are just the legacy
    # fallback for trips saved before the wizard tracked structured items.
    item["included"] = _metadata_string_list(metadata.get("includedItems")) or _split_lines(trip.includes)
    item["notIncluded"] = _metadata_string_list(metadata.get("notIncludedItems")) or _split_lines(trip.excludes)
    item["addons"] = _metadata_string_list(metadata.get("addons"))
    item["packages"] = _wizard_packages_detailed_or_fallback(trip, metadata)
    item["addonsDetailed"] = _wizard_addons_detailed(metadata)
    item["tasks"] = _trip_tasks_detailed_or_fallback(trip, metadata)
    # Not served publicly (schemas.PublicTourDetail drops it, audit 30/11 B6);
    # kept in this dict because it is part of the stored-translation source
    # hash (utils/trip_translation._DETAIL_KEYS). checkoutQuestions is no
    # longer added at all.
    item["postBookingTasks"] = metadata.get("postBookingTasks") or _DEFAULT_POST_BOOKING_TASKS
    item["departures"] = _with_closing_dates(_trip_departures(trip), item.get("bookingLeadDays"))
    from .utils.rich_text import html_to_text, sanitize_rich_html

    # "About this trip" exactly as formatted in the admin editor (sanitized).
    about_html = sanitize_rich_html(metadata.get("aboutHtml"))
    item["descriptionHtml"] = about_html or None
    if about_html and not item.get("description"):
        item["description"] = _split_lines(html_to_text(about_html))
    # "Add custom paragraph" blocks from the trip wizard (Trip Page step) —
    # shown on the trip page after "About this trip".
    paragraphs = []
    for p in metadata.get("customParagraphs") or []:
        if not isinstance(p, dict):
            continue
        content_html = sanitize_rich_html(p.get("contentHtml"))
        content = str(p.get("content") or "").strip() or html_to_text(content_html)
        title = str(p.get("title") or "").strip()
        if content or title:
            paragraphs.append({"title": title, "content": content, "contentHtml": content_html or None})
    item["customParagraphs"] = paragraphs
    # Gallery with caption / alt / linked itinerary day / framing (trip wizard → Photos).
    item["galleryItems"] = _gallery_items(trip, metadata)
    item["heroImageFrame"] = hero_image_frame(item.get("heroImage"), item["galleryItems"])
    # Uploaded programme PDFs (per language). The site only needs to know one
    # exists; the file is mailed by trip-service POST /leads/download behind
    # the email form, and generated from the trip content when none exists.
    pdfs = metadata.get("programPdfs") if isinstance(metadata.get("programPdfs"), dict) else {}
    item["programPdfLanguages"] = [k for k in ("en", "es", "fr") if str(pdfs.get(k) or "").strip()]
    item["hasProgramPdf"] = bool(program_pdf_for(metadata))
    # Per-trip switch (off by default): "arrange your own hotel" note.
    item["allowOwnAccommodation"] = bool(metadata.get("allowOwnAccommodation"))
    # Lead time + cancellation table (platform tests 25/11 #2.15).
    item.update(trip_booking_policy(metadata, db, has_legacy_lines=bool(item.get("cancellation"))))
    # QA 12/12 #4: the balance is due this many days before departure (the
    # booking page shows the real schedule: deposit now, balance on that day).
    from .site_settings import balance_due_days
    from .booking_window import FALLBACK_DEPOSIT_PER_TRAVELER
    item["balanceDueDays"] = balance_due_days(db)
    item["defaultDepositPerTraveler"] = FALLBACK_DEPOSIT_PER_TRAVELER
    item["isPreview"] = False
    return strip_catalogue_dates(item)


def trip_booking_policy(metadata: dict, db: Optional[Session] = None, has_legacy_lines: bool = False) -> dict:
    """The trip's own booking policy (wizard → Pricing → Booking policy, stored
    in trip_metadata.bookingPolicy), else the central Site settings → Booking
    defaults. Legacy WordPress trips that carry their own cancellation lines
    (trip_metadata.cancellation) keep them: no default table is added then."""
    from . import site_settings as ss

    defaults = ss.booking_defaults(db)
    own = metadata.get("bookingPolicy") if isinstance(metadata.get("bookingPolicy"), dict) else None
    if own:
        policy = ss.normalize_booking({**defaults, **{k: v for k, v in own.items() if v not in (None, "")}})
        if not own.get("cancellationTerms"):
            policy["cancellationTerms"] = [] if has_legacy_lines else list(defaults.get("cancellationTerms") or [])
        if "cancellationNote" not in own:
            policy["cancellationNote"] = "" if has_legacy_lines else defaults.get("cancellationNote") or ""
    elif has_legacy_lines:
        policy = {"leadDays": defaults.get("leadDays"), "cancellationTerms": [], "cancellationNote": ""}
    else:
        policy = ss.normalize_booking(defaults)
    return {
        "bookingLeadDays": policy.get("leadDays"),
        "cancellationTerms": policy.get("cancellationTerms") or [],
        "cancellationNote": policy.get("cancellationNote") or None,
    }


class PublicTourCRUD:
    @staticmethod
    def _base_query(db: Session):
        # Coarse pre-filter; _is_public() applies the full rule (incl. visibility).
        # Cast to text so unknown-to-the-DB-enum names in the exclude set don't error.
        return db.query(models.Trip).filter(
            func.lower(func.cast(models.Trip.status, String)).notin_(_NON_PUBLIC_TRIP_STATUSES)
        )

    @staticmethod
    def _is_public(trip: models.Trip, site: Optional[str] = None) -> bool:
        metadata = _parse_trip_metadata(trip)
        return _is_public_trip(trip, metadata) and _matches_site(metadata, site)

    @staticmethod
    def list_public_trips(
        db: Session,
        slugs: Optional[List[str]] = None,
        city: Optional[str] = None,
        limit: Optional[int] = None,
        page: Optional[int] = None,
        site: Optional[str] = None,
        source: Optional[str] = None,
    ):
        query = PublicTourCRUD._base_query(db)
        if slugs:
            query = query.filter(models.Trip.slug.in_(slugs))
        if city:
            query = query.filter(func.lower(models.Trip.destination) == city.lower())
        query = query.order_by(models.Trip.created_at.desc())

        trips = [t for t in query.all() if PublicTourCRUD._is_public(t, site)]
        if source:
            trips = [t for t in trips if t.slug and _parse_trip_metadata(t).get("source") == source]
        total = len(trips)
        if page is not None:
            page = max(page, 1)
            limit = limit or 20
            trips = trips[(page - 1) * limit: (page - 1) * limit + limit]
        elif limit is not None:
            trips = trips[:limit]
        return trips, total, page, limit

    @staticmethod
    def get_public_trip_by_slug(db: Session, slug: str, site: Optional[str] = None) -> Optional[models.Trip]:
        trip = db.query(models.Trip).filter(models.Trip.slug == slug).first()
        if trip is None:
            for t in db.query(models.Trip).all():
                gen_slug = t.slug or re.sub(r'[^a-z0-9]+', '-', (t.title or "").lower()).strip('-')
                if gen_slug == slug or str(t.id) == slug:
                    trip = t
                    break
        if trip is None or not PublicTourCRUD._is_public(trip, site):
            return None
        return trip

    @staticmethod
    def related_slugs(db: Session, trip: models.Trip, limit: int = 4) -> list:
        if not trip.destination:
            return []
        candidates = (
            PublicTourCRUD._base_query(db)
            .filter(func.lower(models.Trip.destination) == trip.destination.lower())
            .filter(models.Trip.id != trip.id)
            .order_by(models.Trip.created_at.desc())
            .limit(limit * 2)
            .all()
        )
        return [t.slug for t in candidates if PublicTourCRUD._is_public(t)][:limit]


# ════════════════════════════════════════
#  PUBLIC DESTINATIONS (architectural-canvas contract)
#
#  Maps admin-created Destination rows (created via A-T-T's Inventory tab)
#  onto the same shape tours_service's seeded destinations use, so
#  architectural-canvas can merge both sources into one listing.
# ════════════════════════════════════════
_COUNTRY_TO_CONTINENT = {
    "Austria": "Europe",
    "Belgium": "Europe",
    "Czech Republic": "Europe",
    "Denmark": "Europe",
    "Finland": "Europe",
    "France": "Europe",
    "Georgia": "Europe",
    "Germany": "Europe",
    "Greece": "Europe",
    "Hungary": "Europe",
    "Italy": "Europe",
    "Latvia": "Europe",
    "Lithuania": "Europe",
    "Netherlands": "Europe",
    "Norway": "Europe",
    "Poland": "Europe",
    "Portugal": "Europe",
    "Romania": "Europe",
    "Russia": "Europe",
    "Slovenia": "Europe",
    "Spain": "Europe",
    "Sweden": "Europe",
    "Switzerland": "Europe",
    "Turkey": "Europe",
    "United Kingdom": "Europe",
    "Armenia": "Europe",
    
    "China": "Asia",
    "India": "Asia",
    "Indonesia": "Asia",
    "Japan": "Asia",
    "Malaysia": "Asia",
    "Singapore": "Asia",
    "South Korea": "Asia",
    "Thailand": "Asia",
    
    "Azerbaijan": "Middle East",
    "Bahrain": "Middle East",
    "Iran": "Middle East",
    "Qatar": "Middle East",
    "United Arab Emirates": "Middle East",
    
    "Morocco": "Africa",
    "South Africa": "Africa",
    
    "Canada": "North & Central America",
    "Cuba": "North & Central America",
    "Mexico": "North & Central America",
    "Panama": "North & Central America",
    "United States": "North & Central America",
    
    "Argentina": "South America",
    "Brazil": "South America",
    "Chile": "South America",
    "Colombia": "South America",
    "Peru": "South America",
    "Uruguay": "South America",
    "Venezuela": "South America",
    
    "Australia": "Oceania",
}

def destination_to_public_out(dest: models.Destination) -> dict:
    return {
        "slug": dest.slug,
        "name": dest.name,
        "country": dest.country,
        "continent": dest.region or _COUNTRY_TO_CONTINENT.get(dest.country) or "Other",
        "latitude": dest.latitude,
        "longitude": dest.longitude,
        "image": dest.cover_image or _PLACEHOLDER_IMAGE,
        "description": dest.description or "",
        "sourceUrl": None,
        "is_featured": dest.is_featured or False,
        "destination_type": dest.destination_type,
    }


class PublicDestinationCRUD:
    @staticmethod
    def _base_query(db: Session):
        return db.query(models.Destination).filter(models.Destination.slug.isnot(None))

    @staticmethod
    def list_public_destinations(
        db: Session,
        q: Optional[str] = None,
        country: Optional[str] = None,
        region: Optional[str] = None,
        slugs: Optional[List[str]] = None,
        exclude: Optional[str] = None,
        limit: Optional[int] = None,
        page: Optional[int] = None,
        is_featured: Optional[bool] = None,
        destination_type: Optional[str] = None,
    ):
        query = PublicDestinationCRUD._base_query(db)
        if q:
            query = query.filter(models.Destination.name.ilike(f"%{q}%"))
        if country:
            query = query.filter(func.lower(models.Destination.country) == country.lower())
        if region:
            query = query.filter(func.lower(models.Destination.region) == region.lower())
        if slugs:
            query = query.filter(models.Destination.slug.in_(slugs))
        if exclude:
            query = query.filter(models.Destination.slug != exclude)
        if is_featured is not None:
            query = query.filter(models.Destination.is_featured == is_featured)
        if destination_type:
            query = query.filter(models.Destination.destination_type == destination_type)
        query = query.order_by(models.Destination.name)

        total = query.count()
        if page is not None:
            page = max(page, 1)
            limit = limit or 20
            query = query.offset((page - 1) * limit).limit(limit)
        elif limit is not None:
            query = query.limit(limit)
        return query.all(), total, page, limit

    @staticmethod
    def get_public_destination_by_slug(db: Session, slug: str) -> Optional[models.Destination]:
        return db.query(models.Destination).filter(models.Destination.slug == slug).first()

    @staticmethod
    @staticmethod
    def list_public_regions(db: Session) -> list:
        destinations = db.query(models.Destination).filter(models.Destination.slug.isnot(None)).all()
        counts = {}
        for d in destinations:
            continent = d.region or _COUNTRY_TO_CONTINENT.get(d.country) or "Other"
            if continent:
                counts[continent] = counts.get(continent, 0) + 1
        return [{"region": name, "count": count} for name, count in sorted(counts.items())]


# ════════════════════════════════════════
#  CMS TRANSLATIONS & DECOUPLED FORMS (Trips)
# ════════════════════════════════════════

def get_translated_page_dict(db: Session, page: models.CmsPage, lang: str) -> dict:
    from .cms_json_translation import translate_cms_body, translate_cms_text
    lang_code = normalize_cms_lang(lang)
    sections_out = []
    
    for sec in page.sections:
        title = None
        subtitle = None
        body = None
        image_url = None
        
        trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language=lang_code).first()
        if trans:
            title = trans.title if trans.title is not None else sec.title
            subtitle = trans.subtitle if trans.subtitle is not None else sec.subtitle
            body = trans.body if trans.body is not None else sec.body
            if trans.image_url is not None:
                image_url = trans.image_url
            else:
                eng_trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language="ENG").first()
                image_url = eng_trans.image_url if (eng_trans and eng_trans.image_url is not None) else sec.image_url
        else:
            # First time fetch: translate from ENG
            eng_trans = db.query(models.CmsSectionTranslation).filter_by(section_id=sec.id, language="ENG").first()
            eng_title = eng_trans.title if eng_trans else sec.title
            eng_subtitle = eng_trans.subtitle if eng_trans else sec.subtitle
            eng_body = eng_trans.body if eng_trans else sec.body
            eng_image = eng_trans.image_url if (eng_trans and eng_trans.image_url is not None) else sec.image_url
            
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
                db.commit()
            else:
                # JSON bodies: label/title values only, URLs never (05/12 C3).
                title = translate_cms_text(eng_title, lang_code)
                subtitle = translate_cms_text(eng_subtitle, lang_code)
                body = translate_cms_body(eng_body, lang_code)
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
                db.commit()
        
        items_out = []
        for item in sec.items:
            item_title = None
            item_subtitle = None
            item_body = None
            item_image = None
            item_link = None
            
            it_trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language=lang_code).first()
            if it_trans:
                item_title = it_trans.title if it_trans.title is not None else item.title
                item_subtitle = it_trans.subtitle if it_trans.subtitle is not None else item.subtitle
                item_body = it_trans.body if it_trans.body is not None else item.body
                if it_trans.image_url is not None:
                    item_image = it_trans.image_url
                else:
                    eng_it = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language="ENG").first()
                    item_image = eng_it.image_url if (eng_it and eng_it.image_url is not None) else item.image_url
                    
                if it_trans.link_url is not None:
                    item_link = it_trans.link_url
                else:
                    eng_it = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language="ENG").first()
                    item_link = eng_it.link_url if (eng_it and eng_it.link_url is not None) else item.link_url
            else:
                # First time fetch: translate from ENG
                eng_it_trans = db.query(models.CmsSectionItemTranslation).filter_by(item_id=item.id, language="ENG").first()
                eng_it_title = eng_it_trans.title if eng_it_trans else item.title
                eng_it_subtitle = eng_it_trans.subtitle if eng_it_trans else item.subtitle
                eng_it_body = eng_it_trans.body if eng_it_trans else item.body
                eng_it_image = eng_it_trans.image_url if (eng_it_trans and eng_it_trans.image_url is not None) else item.image_url
                eng_it_link = eng_it_trans.link_url if (eng_it_trans and eng_it_trans.link_url is not None) else item.link_url
                
                if lang_code == "ENG":
                    item_title = eng_it_title
                    item_subtitle = eng_it_subtitle
                    item_body = eng_it_body
                    item_image = eng_it_image
                    item_link = eng_it_link
                    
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
                    db.commit()
                else:
                    item_title = translate_cms_text(eng_it_title, lang_code)
                    item_subtitle = translate_cms_text(eng_it_subtitle, lang_code)
                    item_body = translate_cms_body(eng_it_body, lang_code)
                    item_image = eng_it_image
                    item_link = eng_it_link
                    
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
                    db.commit()
            
            items_out.append({
                "id": item.id,
                "title": item_title,
                "subtitle": item_subtitle,
                "body": item_body,
                "image_url": item_image,
                "link_url": item_link,
                "sort_order": item.sort_order
            })
            
        from datetime import datetime
        sections_out.append({
            "id": sec.id,
            "section_key": sec.section_key,
            "title": title,
            "subtitle": subtitle,
            "body": body,
            "image_url": image_url,
            "media_json": getattr(sec, "media_json", None),
            "sort_order": sec.sort_order if sec.sort_order is not None else 0,
            "updated_at": sec.updated_at if sec.updated_at is not None else datetime.utcnow(),
            "items": items_out
        })
        
    return {
        "id": page.id,
        "slug": page.slug,
        "title": page.title,
        "is_published": page.is_published if page.is_published is not None else True,
        "sections": sections_out
    }


def _translate_form_option(option: str, lang: str) -> str:
    """Machine-translate a form option / text-block line, keeping the machine parts intact:
    a "value::label" option keeps its value (only the label is translated) and a
    "[text](url)" link keeps its url (only the link text is translated)."""
    from . import translator
    if "::" in option:
        value, label = option.split("::", 1)
        return f"{value}::{translator.translate_text(label, lang)}"
    parts = re.split(r"(\[[^\]]+\]\([^)]+\))", option)
    out = []
    for part in parts:
        m = re.fullmatch(r"\[([^\]]+)\]\(([^)]+)\)", part)
        if m:
            out.append(f"[{translator.translate_text(m.group(1), lang)}]({m.group(2)})")
        elif part.strip():
            lead = part[: len(part) - len(part.lstrip())]
            trail = part[len(part.rstrip()):]
            out.append(lead + translator.translate_text(part.strip(), lang) + trail)
        else:
            out.append(part)
    return "".join(out)


def get_decoupled_models(form_key: str):
    mapping = {
        "contact": (models.FormContactField, models.FormContactFieldTranslation),
        "newsletter": (models.FormNewsletterField, models.FormNewsletterFieldTranslation),
        "passport": (models.FormPassportField, models.FormPassportFieldTranslation),
        "catalog": (models.FormCatalogField, models.FormCatalogFieldTranslation),
    }
    return mapping.get(form_key)


def list_decoupled_forms(db: Session, lang: str = "ENG") -> list[dict]:
    form_keys = ["contact", "newsletter", "passport", "catalog"]
    res = []
    for k in form_keys:
        f = get_decoupled_form(db, k, lang)
        if f:
            res.append(f)
    return res


# Default fields of the Catalog Trip "Get My Budget" popup form (Admin → Content →
# Forms → "Catalog Form"). Seeded the first time the form is read while its table is
# empty — the sub-app lifespan seeder in app.py never runs when mounted by main.py.
# "content" = read-only text block: label is its heading, options are its lines
# ("Term: text" shows the term in bold, [text](url) is a link).
DEFAULT_CATALOG_FORM_FIELDS = [
    {"name": "firstName", "label": "First Name", "field_type": "text", "required": True},
    {"name": "lastName", "label": "Last Name", "field_type": "text", "required": True},
    {"name": "email", "label": "Email", "field_type": "email", "required": True},
    {"name": "phone", "label": "Phone", "field_type": "tel", "required": False},
    {"name": "destination", "label": "Destination", "field_type": "text", "required": False},
    {"name": "groupSize", "label": "Group Size", "field_type": "number", "required": False},
    {"name": "inquiryType", "label": "Inquiry Type", "field_type": "select", "required": True,
     "options": ["Tours", "Conferences", "Trips", "Events", "Presentations and workshops", "Collaboration", "Other"]},
    {"name": "message", "label": "Message", "field_type": "textarea", "required": False},
    {"name": "subscribeNewsletter", "label": "Subscribe Newsletter", "field_type": "select", "required": True,
     "options": ["true::I want to receive the newsletter", "false::I do not want to receive the newsletter"]},
    {"name": "language", "label": "Language", "field_type": "select", "required": True,
     "options": ["English", "French", "Spanish", "Portuguese"]},
    {"name": "privacyNotice", "label": "Data protection", "field_type": "content", "required": False, "options": [
        "Registrar: Arquitectura Lúdica S.L.",
        "Purpose: To respond to all inquiries and questions submitted.",
        "Legitimation: Based on your consent.",
        "Recipients: Your data is hosted on the Flashactiva hosting platform.",
        "You have the right to correct and update your personal information and request its deletion. "
        "You may amend or remove your account information at any time by sending an email to "
        "info@artchitectours.com or to the relevant Control Authority.",
        "More information in [Legal Notice](/about).",
    ]},
]

DEFAULT_NEWSLETTER_FORM_FIELDS = [
    {"name": "firstName", "label": "First Name", "field_type": "text", "required": True},
    {"name": "lastName", "label": "Last Name", "field_type": "text", "required": True},
    {"name": "email", "label": "Email", "field_type": "email", "required": True},
    {"name": "phone", "label": "Phone", "field_type": "tel", "required": False},
    {"name": "destination", "label": "Destination", "field_type": "text", "required": True},
    {"name": "groupSize", "label": "Group Size", "field_type": "number", "required": True},
    {"name": "inquiryType", "label": "Inquiry Type", "field_type": "select", "required": True,
     "options": ["Newsletter Subscription", "Tour Package", "Tailor Made Tour", "Architecture Workshop", "Architecture Talk", "Other"]},
    {"name": "message", "label": "Message", "field_type": "textarea", "required": False},
    # GDPR (QA 12/12 #5): consent is an optional, unticked checkbox.
    {"name": "subscribeNewsletter", "label": "Subscribe to newsletter", "field_type": "checkbox", "required": False},
    {"name": "language", "label": "Preferred language", "field_type": "select", "required": True,
     "options": ["English", "Spanish", "French", "Portuguese"]},
]

DEFAULT_FORM_FIELDS = {
    "catalog": DEFAULT_CATALOG_FORM_FIELDS,
    "newsletter": DEFAULT_NEWSLETTER_FORM_FIELDS,
}


def _ensure_default_form_fields(db: Session, form_key: str, field_model) -> None:
    """Seed a form's default fields when its table is still empty."""
    defaults = DEFAULT_FORM_FIELDS.get(form_key)
    if not defaults or db.query(field_model).count() > 0:
        return
    for idx, f in enumerate(defaults):
        db.add(field_model(
            name=f["name"], label=f["label"], field_type=f["field_type"], required=f["required"],
            options_json=json.dumps(f["options"]) if "options" in f else None, sort_order=idx,
        ))
    try:
        db.commit()
    except Exception:
        db.rollback()


def get_decoupled_form(db: Session, form_key: str, lang: str = "ENG") -> dict | None:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return None
    field_model, trans_model = models_pair
    _ensure_default_form_fields(db, form_key, field_model)
    
    titles = {
        "contact": "Contact Form",
        "newsletter": "Subscribe to our Newsletter",
        "passport": "Passport Registration Form",
        "catalog": "Catalog Form",
    }
    
    descriptions = {
        "newsletter": "Subscribe to our newsletter to receive the latest architecture trips, updates and news.",
        "contact": "Do you want to receive information about one of our services or destinations? Contact us!",
    }

    button_texts = {
        "newsletter": "Newsletter",
        "contact": "Send message",
        "passport": "Register",
        "catalog": "Get budget",
    }

    success_messages = {
        "newsletter": "Subscribed successfully! You will receive updates shortly.",
        "contact": "Thanks — we've received your request.",
        "passport": "Thanks — we've received your registration.",
        "catalog": "Thank you — we've received your request and will send your budget shortly.",
    }
    
    lang_code = normalize_cms_lang(lang)

    # Base form from cms_forms if exists
    cms_form = db.query(models.CmsForm).filter_by(form_key=form_key).first()
    title = (cms_form.title if cms_form and cms_form.title else titles.get(form_key, form_key.replace("-", " ").title()))
    description = (cms_form.description if cms_form and cms_form.description else descriptions.get(form_key))
    button_text = (cms_form.button_text if cms_form and cms_form.button_text else button_texts.get(form_key, "Submit"))
    success_message = (cms_form.success_message if cms_form and cms_form.success_message else success_messages.get(form_key, "Thanks — we've received your submission."))

    if lang_code != "ENG":
        trans = db.query(models.CmsFormTranslation).filter_by(form_key=form_key, language=lang_code).first()
        if trans:
            if trans.title:
                title = trans.title
            if trans.description:
                description = trans.description
            if trans.button_text:
                button_text = trans.button_text
            if trans.success_message:
                success_message = trans.success_message
        else:
            from . import translator
            title = translator.translate_text(title, lang_code)
            if description:
                description = translator.translate_text(description, lang_code)
            if button_text:
                button_text = translator.translate_text(button_text, lang_code)
            if success_message:
                success_message = translator.translate_text(success_message, lang_code)
            
            new_trans = models.CmsFormTranslation(
                form_key=form_key,
                language=lang_code,
                title=title,
                description=description,
                button_text=button_text,
                success_message=success_message,
            )
            db.add(new_trans)
            try:
                db.commit()
            except Exception:
                db.rollback()
        
    fields = db.query(field_model).order_by(field_model.sort_order).all()
    fields_out = []
    
    for f in fields:
        label = f.label
        opts = f.options
        
        if lang_code != "ENG":
            trans = db.query(trans_model).filter_by(field_id=f.id, language=lang_code).first()
            if trans:
                label = trans.label
                opts = trans.options
            else:
                from . import translator
                label = translator.translate_text(f.label, lang_code)
                if f.options:
                    opts = [_translate_form_option(o, lang_code) for o in f.options]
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
        "contact": "1",
        "newsletter": "2",
        "passport": "3",
        "catalog": "4",
    }
    return {
        "id": id_mapping.get(form_key, "999"),
        "form_key": form_key,
        "title": title,
        "description": description,
        "button_text": button_text,
        "success_message": success_message,
        "fields": fields_out
    }


def update_decoupled_form(db: Session, form_key: str, data: dict, lang: str = "ENG") -> dict | None:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return None
    lang_code = normalize_cms_lang(lang)
    
    cms_form = db.query(models.CmsForm).filter_by(form_key=form_key).first()
    if not cms_form:
        cms_form = models.CmsForm(form_key=form_key)
        db.add(cms_form)
        db.commit()
        db.refresh(cms_form)
        
    if lang_code == "ENG":
        if "title" in data:
            cms_form.title = data["title"]
        if "description" in data:
            cms_form.description = data["description"]
        if "button_text" in data:
            cms_form.button_text = data["button_text"]
        if "success_message" in data:
            cms_form.success_message = data["success_message"]
        db.commit()
        
        from . import translator
        for other_lang in ["ESP", "FRA"]:
            trans = db.query(models.CmsFormTranslation).filter_by(form_key=form_key, language=other_lang).first()
            if not trans:
                trans = models.CmsFormTranslation(
                    form_key=form_key,
                    language=other_lang,
                    title=translator.translate_text(cms_form.title, other_lang) if cms_form.title else None,
                    description=translator.translate_text(cms_form.description, other_lang) if cms_form.description else None,
                    button_text=translator.translate_text(cms_form.button_text, other_lang) if cms_form.button_text else None,
                    success_message=translator.translate_text(cms_form.success_message, other_lang) if cms_form.success_message else None,
                )
                db.add(trans)
        db.commit()
    else:
        trans = db.query(models.CmsFormTranslation).filter_by(form_key=form_key, language=lang_code).first()
        if not trans:
            trans = models.CmsFormTranslation(form_key=form_key, language=lang_code)
            db.add(trans)
        if "title" in data:
            trans.title = data["title"]
        if "description" in data:
            trans.description = data["description"]
        if "button_text" in data:
            trans.button_text = data["button_text"]
        if "success_message" in data:
            trans.success_message = data["success_message"]
        db.commit()
        
    return get_decoupled_form(db, form_key, lang)


def get_decoupled_field(db: Session, form_key: str, field_id: str) -> any:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return None
    field_model, _ = models_pair
    return db.query(field_model).filter_by(id=field_id).first()


def create_decoupled_field(db: Session, form_key: str, data: dict, lang: str = "ENG") -> any:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return None
    field_model, trans_model = models_pair
    
    lang_code = normalize_cms_lang(lang)
    import json
    
    opts = data.get("options")
    options_json = json.dumps(opts) if opts is not None else None
    
    # Calculate sort order
    count = db.query(field_model).count()
    
    field = field_model(
        name=data["name"],
        label=data["label"],
        field_type=data.get("field_type", "text"),
        required=data.get("required", False),
        options_json=options_json,
        sort_order=data.get("sort_order", count)
    )
    db.add(field)
    db.commit()
    db.refresh(field)
    
    # Pre-translate to other supported languages if ENG
    if lang_code == "ENG":
        from . import translator
        for other_lang in ["ESP", "FRA"]:
            t_label = translator.translate_text(field.label, other_lang)
            t_opts = None
            if opts:
                t_opts = [_translate_form_option(o, other_lang) for o in opts]
            
            t_trans = trans_model(
                field_id=field.id,
                language=other_lang,
                label=t_label,
                options_json=json.dumps(t_opts) if t_opts is not None else None
            )
            db.add(t_trans)
        db.commit()
    else:
        # Save explicitly for the requested language
        trans = trans_model(
            field_id=field.id,
            language=lang_code,
            label=data["label"],
            options_json=options_json
        )
        db.add(trans)
        db.commit()
        
    db.refresh(field)
    return field


def update_decoupled_field(db: Session, form_key: str, field_id: str, data: dict, lang: str = "ENG") -> any:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return None
    field_model, trans_model = models_pair
    
    field = db.query(field_model).filter_by(id=field_id).first()
    if not field:
        return None
        
    lang_code = normalize_cms_lang(lang)
    import json
    opts = data.get("options")
    options_json = json.dumps(opts) if opts is not None else None
    
    if lang_code == "ENG":
        if "name" in data:
            field.name = data["name"]
        if "label" in data:
            field.label = data["label"]
        if "field_type" in data:
            field.field_type = data["field_type"]
        if "required" in data:
            field.required = data["required"]
        if "options" in data:
            field.options_json = options_json
        if "sort_order" in data:
            field.sort_order = data["sort_order"]
        db.commit()
        
        # Update/create translations on ENG update
        from . import translator
        for other_lang in ["ESP", "FRA"]:
            trans = db.query(trans_model).filter_by(field_id=field.id, language=other_lang).first()
            t_label = translator.translate_text(field.label, other_lang)
            t_opts = None
            if opts:
                t_opts = [_translate_form_option(o, other_lang) for o in opts]
                
            if trans:
                trans.label = t_label
                trans.options_json = json.dumps(t_opts) if t_opts is not None else None
            else:
                trans = trans_model(
                    field_id=field.id,
                    language=other_lang,
                    label=t_label,
                    options_json=json.dumps(t_opts) if t_opts is not None else None
                )
                db.add(trans)
        db.commit()
    else:
        # Update translation table directly
        trans = db.query(trans_model).filter_by(field_id=field.id, language=lang_code).first()
        if not trans:
            trans = trans_model(field_id=field.id, language=lang_code)
            db.add(trans)
        if "label" in data:
            trans.label = data["label"]
        if "options" in data:
            trans.options_json = options_json
        db.commit()
        
    db.refresh(field)
    return field


def delete_decoupled_field(db: Session, form_key: str, field_id: str) -> bool:
    models_pair = get_decoupled_models(form_key)
    if not models_pair:
        return False
    field_model, _ = models_pair
    field = db.query(field_model).filter_by(id=field_id).first()
    if not field:
        return False
    db.delete(field)
    db.commit()
    return True



