from typing import Optional, List, Tuple
from datetime import datetime, timezone
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import models, schemas


class ContactFolderCRUD:
    @staticmethod
    def get_all(db: Session) -> List[models.ContactFolder]:
        return db.query(models.ContactFolder).order_by(models.ContactFolder.created_at.desc()).all()

    @staticmethod
    def create(db: Session, data: schemas.ContactFolderCreate, created_by: Optional[str]) -> models.ContactFolder:
        folder = models.ContactFolder(name=data.name, created_by=created_by)
        db.add(folder)
        db.commit()
        db.refresh(folder)
        return folder

    @staticmethod
    def update(db: Session, folder_id: str, data: schemas.ContactFolderCreate) -> Optional[models.ContactFolder]:
        folder = db.query(models.ContactFolder).filter(models.ContactFolder.id == folder_id).first()
        if not folder:
            return None
        folder.name = data.name
        db.commit()
        db.refresh(folder)
        return folder

    @staticmethod
    def delete(db: Session, folder_id: str) -> bool:
        folder = db.query(models.ContactFolder).filter(models.ContactFolder.id == folder_id).first()
        if not folder:
            return False
        db.delete(folder)
        db.commit()
        return True


class ContactAttributeCRUD:
    @staticmethod
    def get_all(db: Session) -> List[models.ContactAttribute]:
        # Dictionary order: standard groups first (seeded sort_order), then
        # custom fields in the order they were added.
        return (
            db.query(models.ContactAttribute)
            .order_by(
                models.ContactAttribute.sort_order.asc().nullslast(),
                models.ContactAttribute.created_at.asc(),
            )
            .all()
        )

    @staticmethod
    def get_by_id(db: Session, attribute_id: str) -> Optional[models.ContactAttribute]:
        return db.query(models.ContactAttribute).filter(models.ContactAttribute.id == attribute_id).first()

    @staticmethod
    def get_by_name(db: Session, name: str) -> Optional[models.ContactAttribute]:
        from sqlalchemy import func as _func
        return (
            db.query(models.ContactAttribute)
            .filter(_func.lower(models.ContactAttribute.name) == (name or "").strip().lower())
            .first()
        )

    @staticmethod
    def create(db: Session, data: schemas.ContactAttributeCreate, created_by: Optional[str]) -> models.ContactAttribute:
        sort_order = data.sort_order
        if sort_order is None:
            from sqlalchemy import func as _func
            current_max = db.query(_func.max(models.ContactAttribute.sort_order)).scalar()
            sort_order = (current_max or 0) + 10
        attr = models.ContactAttribute(
            name=data.name,
            type=data.type,
            label=(data.label or "").strip() or None,
            field_group=(data.field_group or "custom").strip() or "custom",
            options=[str(o).strip() for o in (data.options or []) if str(o).strip()],
            is_system=False,
            sort_order=sort_order,
            maps_to_column=data.maps_to_column,
            created_by=created_by,
        )
        db.add(attr)
        db.commit()
        db.refresh(attr)
        return attr

    @staticmethod
    def update(db: Session, attr: models.ContactAttribute, data: schemas.ContactAttributeUpdate) -> models.ContactAttribute:
        changes = data.model_dump(exclude_unset=True)
        if attr.is_system:
            # Standard fields keep their storage contract.
            changes.pop("type", None)
            changes.pop("maps_to_column", None)
        if "label" in changes:
            attr.label = (changes["label"] or "").strip() or None
        if "field_group" in changes and changes["field_group"] is not None:
            attr.field_group = changes["field_group"].strip() or "custom"
        if "options" in changes and changes["options"] is not None:
            attr.options = [str(o).strip() for o in changes["options"] if str(o).strip()]
        if "sort_order" in changes and changes["sort_order"] is not None:
            attr.sort_order = changes["sort_order"]
        if "type" in changes and changes["type"] is not None:
            attr.type = changes["type"]
        if "maps_to_column" in changes:
            attr.maps_to_column = changes["maps_to_column"]
        db.commit()
        db.refresh(attr)
        return attr

    @staticmethod
    def delete(db: Session, attribute_id: str) -> bool:
        attr = db.query(models.ContactAttribute).filter(models.ContactAttribute.id == attribute_id).first()
        if not attr:
            return False
        db.delete(attr)
        db.commit()
        return True


class ContactListCRUD:
    @staticmethod
    def get_all(
        db: Session, folder_id: Optional[str] = None, include_archived: bool = False
    ) -> List[models.ContactList]:
        q = db.query(models.ContactList)
        if folder_id:
            q = q.filter(models.ContactList.folder_id == folder_id)
        if not include_archived:
            q = q.filter(models.ContactList.archived_at.is_(None))
        return q.order_by(models.ContactList.created_at.desc()).all()

    # Inquiry-type labels used in the list mapping → the tours site's
    # inquiries.form_type values (matched with LIKE).
    _TOURS_FORM_TYPES = {
        "Tailor-made Tours": "tailor-made",
        "Tour Package Inquiry": "tour-package",
        "Architecture Workshops": "workshop",
        "Architecture Talks": "talk",
        "Newsletter Subscription": "newsletter",
        "Tour Bookings": "booking",
    }

    @staticmethod
    def classify_trip_inquiry_type(inquiry_type: Optional[str]) -> str:
        """Same rule trip-service's _sync_inquiry_contact uses when a new
        trips-site inquiry arrives (keep the two in sync)."""
        value = (inquiry_type or "").lower()
        if "workshops" in value:
            return "Architecture Workshops"
        if "talk" in value:
            return "Architecture Talks"
        if "tailor" in value or "collaboration" in value:
            return "Tailor-made Tours"
        if "newsletter" in value:
            return "Newsletter Subscription"
        if "booking" in value:
            return "Tour Bookings"
        return "Tour Package Inquiry"

    @staticmethod
    def _sync_memberships_retroactively(db: Session, obj: models.ContactList):
        """Adds the contacts of EXISTING website inquiries of the mapped types
        to the list (new inquiries are added by the tours/trips services as
        they arrive). Reads both the tours site (tours.inquiries) and the
        trips site (trip.inquiries) — it used to read tours only."""
        if not obj.inquiry_types:
            return
        from sqlalchemy.sql import text
        wanted = set(obj.inquiry_types)
        emails: set = set()

        for inq_type in wanted:
            db_ft = ContactListCRUD._TOURS_FORM_TYPES.get(inq_type)
            if not db_ft:
                continue
            try:
                rows = db.execute(
                    text("SELECT DISTINCT email FROM tours.inquiries WHERE LOWER(form_type) LIKE :ft"),
                    {"ft": f"%{db_ft.lower()}%"}
                ).fetchall()
                emails.update(r[0] for r in rows if r[0])
            except Exception as e:
                db.rollback()
                print(f"[Retroactive Sync] tours.inquiries not readable for type {inq_type}: {e}")

        try:
            rows = db.execute(text("SELECT DISTINCT email, inquiry_type FROM trip.inquiries")).fetchall()
            for email, inquiry_type in rows:
                if email and ContactListCRUD.classify_trip_inquiry_type(inquiry_type) in wanted:
                    emails.add(email)
        except Exception as e:
            db.rollback()
            print(f"[Retroactive Sync] trip.inquiries not readable: {e}")

        if not emails:
            return
        try:
            from sqlalchemy import func as _func
            lowered = {e.strip().lower() for e in emails if e and e.strip()}
            contacts = (
                db.query(models.Contact)
                .filter(_func.lower(models.Contact.email).in_(lowered))
                .all()
            ) if lowered else []
            existing = {
                m.contact_id for m in
                db.query(models.ListMembership.contact_id).filter(models.ListMembership.list_id == obj.id).all()
            }
            for contact in contacts:
                if contact.id not in existing:
                    db.add(models.ListMembership(contact_id=contact.id, list_id=obj.id))
                    existing.add(contact.id)
            db.commit()
        except Exception as e:
            db.rollback()
            print(f"[Retroactive Sync Error] list {obj.id}: {e}")

    @staticmethod
    def get_by_id(db: Session, list_id: str) -> Optional[models.ContactList]:
        return db.query(models.ContactList).filter(models.ContactList.id == list_id).first()

    @staticmethod
    def create(db: Session, data: schemas.ContactListCreate) -> models.ContactList:
        obj = models.ContactList(
            name=data.name,
            description=data.description,
            folder_id=data.folder_id,
            inquiry_types=data.inquiry_types or []
        )
        db.add(obj)
        db.commit()
        db.refresh(obj)
        ContactListCRUD._sync_memberships_retroactively(db, obj)
        return obj

    @staticmethod
    def update(db: Session, list_id: str, data: schemas.ContactListUpdate) -> Optional[models.ContactList]:
        obj = ContactListCRUD.get_by_id(db, list_id)
        if not obj:
            return None
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(obj, field, value)
        db.commit()
        db.refresh(obj)
        ContactListCRUD._sync_memberships_retroactively(db, obj)
        return obj

    @staticmethod
    def delete(db: Session, list_id: str) -> bool:
        obj = ContactListCRUD.get_by_id(db, list_id)
        if not obj:
            return False
        db.delete(obj)
        db.commit()
        return True

    @staticmethod
    def archive(db: Session, list_id: str) -> Optional[models.ContactList]:
        """Soft-archive instead of delete — the list stops showing up in the
        default list view (get_all's include_archived=False) but stays
        intact for lists still referenced by past campaigns, which hard
        delete already blocks via FK integrity anyway."""
        obj = ContactListCRUD.get_by_id(db, list_id)
        if not obj:
            return None
        if obj.archived_at is None:
            obj.archived_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(obj)
        return obj

    @staticmethod
    def unarchive(db: Session, list_id: str) -> Optional[models.ContactList]:
        obj = ContactListCRUD.get_by_id(db, list_id)
        if not obj:
            return None
        if obj.archived_at is not None:
            obj.archived_at = None
            db.commit()
            db.refresh(obj)
        return obj

    @staticmethod
    def contact_count(db: Session, list_id: str) -> int:
        return db.query(models.ListMembership).filter(models.ListMembership.list_id == list_id).count()

    @staticmethod
    def get_member_contacts(db: Session, list_id: str) -> List[models.Contact]:
        return (
            db.query(models.Contact)
            .join(models.ListMembership, models.ListMembership.contact_id == models.Contact.id)
            .filter(models.ListMembership.list_id == list_id)
            .all()
        )


class ContactCRUD:
    @staticmethod
    def get_all(
        db: Session,
        skip: int = 0,
        limit: int = 50,
        list_id: Optional[str] = None,
        folder_id: Optional[str] = None,
        search: Optional[str] = None,
        status: Optional[str] = None,
        language: Optional[str] = None,
        client_type: Optional[str] = None,
        newsletter: Optional[str] = None,
    ) -> Tuple[List[models.Contact], int]:
        q = db.query(models.Contact)
        if list_id:
            q = q.join(models.ListMembership, models.ListMembership.contact_id == models.Contact.id).filter(
                models.ListMembership.list_id == list_id
            )
        if folder_id:
            q = q.filter(models.Contact.folder_id == folder_id)
        if search:
            from sqlalchemy import or_
            like = f"%{search}%"
            q = q.filter(
                or_(
                    models.Contact.email.ilike(like),
                    models.Contact.first_name.ilike(like),
                    models.Contact.last_name.ilike(like)
                )
            )
        if status:
            q = q.filter(models.Contact.status == status)
        # Real Postgres deployment throughout this codebase (see the Step 4/18
        # segments engine and test suite, both built against Postgres) — these
        # push down via the JSON ->> operator instead of loading every
        # matching row into Python just to filter/paginate it there.
        if language:
            like = f"%{language}%"
            from sqlalchemy import or_
            q = q.filter(or_(
                models.Contact.language.ilike(like),
                models.Contact.attributes.op("->>")("idioma").ilike(like),
            ))
        if client_type:
            q = q.filter(models.Contact.attributes.op("->>")("tipo_de_cliente").ilike(f"%{client_type}%"))
        if newsletter:
            q = q.filter(models.Contact.attributes.op("->>")("bd_newsletter").ilike(f"%{newsletter}%"))

        total = q.count()
        items = q.order_by(models.Contact.created_at.desc()).offset(skip).limit(limit).all()
        return items, total

    @staticmethod
    def get_by_id(db: Session, contact_id: str) -> Optional[models.Contact]:
        return db.query(models.Contact).filter(models.Contact.id == contact_id).first()

    @staticmethod
    def get_by_email(db: Session, email: str) -> Optional[models.Contact]:
        # Unique 02/12: one marketing contact per email ignoring case / blanks
        # (uq_brevo_contacts_email_ci); the exact match wins.
        if not email:
            return None
        exact = db.query(models.Contact).filter(models.Contact.email == email).first()
        if exact is not None:
            return exact
        key = email.strip().lower()
        return db.query(models.Contact).filter(func.lower(func.trim(models.Contact.email)) == key).first() if key else None

    @staticmethod
    def create(db: Session, data: schemas.ContactCreate) -> models.Contact:
        contact = models.Contact(
            email=data.email,
            first_name=data.first_name,
            last_name=data.last_name,
            phone=data.phone,
            country=data.country,
            language=data.language,
            tags=data.tags or [],
            status=data.status,
            attributes=data.attributes,
            folder_id=data.folder_id,
        )
        db.add(contact)
        db.commit()
        db.refresh(contact)
        for list_id in data.list_ids:
            db.add(models.ListMembership(contact_id=contact.id, list_id=list_id))
        if data.list_ids:
            db.commit()
        return contact

    @staticmethod
    def update(db: Session, contact_id: str, data: schemas.ContactUpdate) -> Optional[models.Contact]:
        contact = ContactCRUD.get_by_id(db, contact_id)
        if not contact:
            return None
        updates = data.model_dump(exclude_unset=True)
        if updates.get("status") == models.ContactStatus.UNSUBSCRIBED and contact.status != models.ContactStatus.UNSUBSCRIBED:
            contact.unsubscribed_at = datetime.now(timezone.utc)
        for field, value in updates.items():
            setattr(contact, field, value)
        db.commit()
        db.refresh(contact)
        return contact

    @staticmethod
    def delete(db: Session, contact_id: str) -> bool:
        contact = ContactCRUD.get_by_id(db, contact_id)
        if not contact:
            return False
        db.delete(contact)
        db.commit()
        return True

    @staticmethod
    def add_to_list(db: Session, contact_id: str, list_id: str, actor_id: Optional[str] = None) -> None:
        exists = (
            db.query(models.ListMembership)
            .filter(models.ListMembership.contact_id == contact_id, models.ListMembership.list_id == list_id)
            .first()
        )
        if not exists:
            db.add(models.ListMembership(contact_id=contact_id, list_id=list_id))
            db.add(models.ListMembershipEvent(
                contact_id=contact_id, list_id=list_id,
                action=models.ListMembershipAction.ADDED, actor_id=actor_id,
            ))
            db.commit()

    @staticmethod
    def remove_from_list(db: Session, contact_id: str, list_id: str, actor_id: Optional[str] = None) -> bool:
        """Returns True if a membership row was actually deleted (False if
        the contact wasn't a member of this list — matches add_to_list_bulk's
        "skip if not applicable" semantics)."""
        deleted = db.query(models.ListMembership).filter(
            models.ListMembership.contact_id == contact_id, models.ListMembership.list_id == list_id
        ).delete()
        if deleted:
            db.add(models.ListMembershipEvent(
                contact_id=contact_id, list_id=list_id,
                action=models.ListMembershipAction.REMOVED, actor_id=actor_id,
            ))
        db.commit()
        return bool(deleted)

    @staticmethod
    def add_to_list_bulk(
        db: Session, contact_ids: List[str], list_id: str, actor_id: Optional[str] = None
    ) -> Tuple[int, int]:
        """Adds each contact to the list, skipping ones already a member.
        Returns (added, skipped)."""
        existing_ids = {
            row[0] for row in db.query(models.ListMembership.contact_id)
            .filter(models.ListMembership.list_id == list_id, models.ListMembership.contact_id.in_(contact_ids))
            .all()
        }
        added = 0
        for contact_id in contact_ids:
            if contact_id in existing_ids:
                continue
            db.add(models.ListMembership(contact_id=contact_id, list_id=list_id))
            db.add(models.ListMembershipEvent(
                contact_id=contact_id, list_id=list_id,
                action=models.ListMembershipAction.ADDED, actor_id=actor_id,
            ))
            existing_ids.add(contact_id)
            added += 1
        if added:
            db.commit()
        return added, len(contact_ids) - added

    @staticmethod
    def get_list_membership_events(
        db: Session,
        list_id: Optional[str] = None,
        contact_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[models.ListMembershipEvent]:
        q = db.query(models.ListMembershipEvent)
        if list_id:
            q = q.filter(models.ListMembershipEvent.list_id == list_id)
        if contact_id:
            q = q.filter(models.ListMembershipEvent.contact_id == contact_id)
        return q.order_by(models.ListMembershipEvent.created_at.desc()).limit(limit).all()


class ContactExternalDataCRUD:
    @staticmethod
    def get_by_contact(db: Session, contact_id: str) -> Optional[models.ContactExternalData]:
        return db.query(models.ContactExternalData).filter(
            models.ContactExternalData.contact_id == contact_id
        ).first()

    @staticmethod
    def upsert(
        db: Session, contact_id: str, data: schemas.ContactExternalDataUpsert, added_by: Optional[str]
    ) -> models.ContactExternalData:
        obj = ContactExternalDataCRUD.get_by_contact(db, contact_id)
        updates = data.model_dump(exclude_unset=True)
        if not obj:
            obj = models.ContactExternalData(contact_id=contact_id, added_by=added_by)
            db.add(obj)
        for field, value in updates.items():
            setattr(obj, field, value)
        obj.added_by = added_by
        db.commit()
        db.refresh(obj)

        # External data updates must update the Contact — merge into attributes
        # so it renders wherever the existing attributes JSON already renders.
        contact = ContactCRUD.get_by_id(db, contact_id)
        if contact:
            attrs = dict(contact.attributes or {})
            attrs["external_data"] = {
                "passport_number": obj.passport_number,
                "passport_expiry": obj.passport_expiry,
                "nationality": obj.nationality,
                "document_type": obj.document_type,
                "notes": obj.notes,
            }
            contact.attributes = attrs
            db.commit()
        return obj


class ContactMessageCRUD:
    @staticmethod
    def get_thread(db: Session, contact_id: str) -> List[models.ContactMessage]:
        return (
            db.query(models.ContactMessage)
            .filter(models.ContactMessage.contact_id == contact_id)
            .order_by(models.ContactMessage.created_at.asc())
            .all()
        )

    @staticmethod
    def add_outbound(
        db: Session, contact_id: str, data: schemas.ContactMessageCreate, created_by: Optional[str]
    ) -> models.ContactMessage:
        msg = models.ContactMessage(
            contact_id=contact_id, inquiry_ref=data.inquiry_ref, subject=data.subject,
            body=data.body, direction=models.MessageDirection.OUTBOUND, created_by=created_by,
        )
        db.add(msg)
        db.commit()
        db.refresh(msg)
        return msg

    @staticmethod
    def add_inbound(db: Session, contact_id: str, data: schemas.InboundReplyRequest) -> models.ContactMessage:
        msg = models.ContactMessage(
            contact_id=contact_id, inquiry_ref=data.inquiry_ref, subject=data.subject,
            body=data.body, direction=models.MessageDirection.INBOUND,
        )
        db.add(msg)
        db.commit()
        db.refresh(msg)
        return msg


class SegmentCRUD:
    @staticmethod
    def get_all(db: Session) -> List[models.Segment]:
        return db.query(models.Segment).order_by(models.Segment.created_at.desc()).all()

    @staticmethod
    def get_by_id(db: Session, segment_id: str) -> Optional[models.Segment]:
        return db.query(models.Segment).filter(models.Segment.id == segment_id).first()

    @staticmethod
    def create(db: Session, data: schemas.SegmentCreate, created_by: Optional[str]) -> models.Segment:
        obj = models.Segment(
            name=data.name, category=data.category, criteria=data.criteria, created_by=created_by
        )
        db.add(obj)
        db.commit()
        db.refresh(obj)
        return obj

    @staticmethod
    def update(db: Session, segment_id: str, data: schemas.SegmentUpdate) -> Optional[models.Segment]:
        obj = SegmentCRUD.get_by_id(db, segment_id)
        if not obj:
            return None
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(obj, field, value)
        db.commit()
        db.refresh(obj)
        return obj

    @staticmethod
    def delete(db: Session, segment_id: str) -> bool:
        obj = SegmentCRUD.get_by_id(db, segment_id)
        if not obj:
            return False
        db.delete(obj)
        db.commit()
        return True


class TemplateCRUD:
    @staticmethod
    def get_all(db: Session, include_archived: bool = False) -> List[models.Template]:
        q = db.query(models.Template)
        if not include_archived:
            q = q.filter(models.Template.archived_at.is_(None))
        return q.order_by(models.Template.created_at.desc()).all()

    @staticmethod
    def get_by_id(db: Session, template_id: str) -> Optional[models.Template]:
        return db.query(models.Template).filter(models.Template.id == template_id).first()

    @staticmethod
    def create(db: Session, data: schemas.TemplateCreate, created_by: Optional[str]) -> models.Template:
        obj = models.Template(
            name=data.name, description=data.description, subject=data.subject, content=data.content,
            thumbnail=data.thumbnail, is_predefined=False, created_by=created_by,
            sender_name=(data.sender_name or "").strip() or None,
            sender_email=data.sender_email,
            reply_to_email=data.reply_to_email,
            preview_text=(data.preview_text or "").strip() or None,
        )
        db.add(obj)
        db.commit()
        db.refresh(obj)
        return obj

    @staticmethod
    def delete(db: Session, template_id: str) -> bool:
        obj = TemplateCRUD.get_by_id(db, template_id)
        if not obj or obj.is_predefined:
            return False
        db.delete(obj)
        db.commit()
        return True

    @staticmethod
    def archive(db: Session, template_id: str) -> Optional[models.Template]:
        obj = TemplateCRUD.get_by_id(db, template_id)
        if not obj:
            return None
        if obj.archived_at is None:
            obj.archived_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(obj)
        return obj

    @staticmethod
    def unarchive(db: Session, template_id: str) -> Optional[models.Template]:
        obj = TemplateCRUD.get_by_id(db, template_id)
        if not obj:
            return None
        if obj.archived_at is not None:
            obj.archived_at = None
            db.commit()
            db.refresh(obj)
        return obj


class CampaignCRUD:
    @staticmethod
    def get_all(db: Session) -> List[models.Campaign]:
        return db.query(models.Campaign).order_by(models.Campaign.created_at.desc()).all()

    @staticmethod
    def get_by_id(db: Session, campaign_id: str) -> Optional[models.Campaign]:
        return db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()

    @staticmethod
    def _apply_template(db: Session, obj: models.Campaign) -> None:
        """A campaign that uses a template always carries the template's
        CURRENT html (re-copied on every create/update and again at send)."""
        if not obj.template_id:
            return
        template = TemplateCRUD.get_by_id(db, obj.template_id)
        if template is None:
            return
        if (template.content or "").strip():
            obj.content = template.content
        if not (obj.subject or "").strip():
            obj.subject = template.subject
        if not obj.preview_text and template.preview_text:
            obj.preview_text = template.preview_text

    @staticmethod
    def create(db: Session, data: schemas.CampaignCreate) -> models.Campaign:
        obj = models.Campaign(
            name=data.name,
            subject=(data.subject or "").strip() or None,
            content=data.content or "",
            list_id=data.list_id,
            segment_id=data.segment_id,
            template_id=data.template_id,
            scheduled_at=data.scheduled_at,
            status=models.CampaignStatus.SCHEDULED if data.scheduled_at else models.CampaignStatus.DRAFT,
            sender=data.sender,
            sender_name=(data.sender_name or "").strip() or None,
            sender_email=data.sender_email,
            reply_to_email=data.reply_to_email,
            preview_text=(data.preview_text or "").strip() or None,
            failed_count=0,
        )
        CampaignCRUD._apply_template(db, obj)
        obj.subject = obj.subject or data.name
        obj.content = obj.content or ""
        db.add(obj)
        db.commit()
        db.refresh(obj)
        return obj

    @staticmethod
    def recipient_count(db: Session, campaign_id: str) -> int:
        """Recipients the email was actually sent to — failures excluded
        (they are reported separately as failed_count)."""
        from .services import campaign_counts
        sent, _failed = campaign_counts(db, campaign_id)
        return sent

    @staticmethod
    def get_recipients(
        db: Session, campaign_id: str, skip: int = 0, limit: int = 100
    ) -> List[models.CampaignRecipient]:
        return (
            db.query(models.CampaignRecipient)
            .filter(models.CampaignRecipient.campaign_id == campaign_id)
            .order_by(models.CampaignRecipient.queued_at.desc())
            .offset(skip).limit(limit).all()
        )

    @staticmethod
    def update(db: Session, campaign_id: str, data: schemas.CampaignUpdate) -> Optional[models.Campaign]:
        obj = CampaignCRUD.get_by_id(db, campaign_id)
        if not obj:
            return None
        for field, value in data.model_dump(exclude_unset=True).items():
            if field in ("subject", "sender_name", "preview_text") and isinstance(value, str):
                value = value.strip() or None
            if field == "subject" and not value:
                continue  # subject is NOT NULL; keep the current one
            setattr(obj, field, value)
        CampaignCRUD._apply_template(db, obj)
        if obj.content is None:
            obj.content = ""
        db.commit()
        db.refresh(obj)
        return obj

    @staticmethod
    def delete(db: Session, campaign_id: str) -> bool:
        obj = CampaignCRUD.get_by_id(db, campaign_id)
        if not obj:
            return False
        db.delete(obj)
        db.commit()
        return True

    @staticmethod
    def add_attachment(db: Session, campaign_id: str, filename: str, url: str) -> models.CampaignAttachment:
        att = models.CampaignAttachment(campaign_id=campaign_id, filename=filename, url=url)
        db.add(att)
        db.commit()
        db.refresh(att)
        return att


class FormCRUD:
    @staticmethod
    def get_all(db: Session) -> List[models.Form]:
        return db.query(models.Form).order_by(models.Form.created_at.desc()).all()

    @staticmethod
    def get_by_id(db: Session, form_id: str) -> Optional[models.Form]:
        return db.query(models.Form).filter(models.Form.id == form_id).first()

    @staticmethod
    def create(db: Session, data: schemas.FormCreate, created_by: Optional[str]) -> models.Form:
        obj = models.Form(
            name=data.name,
            list_id=data.list_id,
            fields=[f.model_dump() for f in data.fields],
            created_by=created_by,
        )
        db.add(obj)
        db.commit()
        db.refresh(obj)
        return obj

    @staticmethod
    def delete(db: Session, form_id: str) -> bool:
        obj = FormCRUD.get_by_id(db, form_id)
        if not obj:
            return False
        db.delete(obj)
        db.commit()
        return True


class AutomationCRUD:
    @staticmethod
    def get_all(db: Session) -> List[models.Automation]:
        return db.query(models.Automation).order_by(models.Automation.created_at.desc()).all()

    @staticmethod
    def get_by_id(db: Session, automation_id: str) -> Optional[models.Automation]:
        return db.query(models.Automation).filter(models.Automation.id == automation_id).first()

    @staticmethod
    def get_active_by_trigger(db: Session, trigger_type, list_id: Optional[str] = None) -> List[models.Automation]:
        target_str = trigger_type.value if hasattr(trigger_type, "value") else str(trigger_type)
        automations = (
            db.query(models.Automation)
            .filter(models.Automation.status == models.AutomationStatus.ACTIVE)
            .all()
        )
        res = []
        for a in automations:
            a_trigger = a.trigger_type.value if hasattr(a.trigger_type, "value") else str(a.trigger_type)
            if a_trigger == target_str:
                cfg_list = (a.trigger_config or {}).get("list_id")
                if list_id is not None and cfg_list:
                    if cfg_list == list_id:
                        res.append(a)
                else:
                    res.append(a)
        return res

    @staticmethod
    def create(db: Session, data: schemas.AutomationCreate, created_by: Optional[str]) -> models.Automation:
        obj = models.Automation(
            name=data.name, trigger_type=data.trigger_type, trigger_config=data.trigger_config,
            status=models.AutomationStatus.INACTIVE, created_by=created_by,
        )
        db.add(obj)
        db.commit()
        db.refresh(obj)
        return obj

    @staticmethod
    def update(db: Session, automation_id: str, data: schemas.AutomationUpdate) -> Optional[models.Automation]:
        obj = AutomationCRUD.get_by_id(db, automation_id)
        if not obj:
            return None
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(obj, field, value)
        db.commit()
        db.refresh(obj)
        return obj

    @staticmethod
    def delete(db: Session, automation_id: str) -> bool:
        obj = AutomationCRUD.get_by_id(db, automation_id)
        if not obj:
            return False
        db.delete(obj)
        db.commit()
        return True

    @staticmethod
    def add_message(db: Session, automation_id: str, data: schemas.AutomationMessageCreate) -> models.AutomationMessage:
        msg = models.AutomationMessage(
            automation_id=automation_id, step_type=data.step_type, subject=data.subject, content=data.content,
            step_order=data.step_order, delay_minutes=data.delay_minutes, config=data.config,
            next_step_id=data.next_step_id, branch_true_step_id=data.branch_true_step_id,
            branch_false_step_id=data.branch_false_step_id,
        )
        db.add(msg)
        db.commit()
        db.refresh(msg)
        return msg

    @staticmethod
    def get_message(db: Session, message_id: str) -> Optional[models.AutomationMessage]:
        return db.query(models.AutomationMessage).filter(models.AutomationMessage.id == message_id).first()

    @staticmethod
    def update_message(db: Session, message_id: str, data: schemas.AutomationMessageUpdate) -> Optional[models.AutomationMessage]:
        msg = AutomationCRUD.get_message(db, message_id)
        if not msg:
            return None
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(msg, field, value)
        db.commit()
        db.refresh(msg)
        return msg

    @staticmethod
    def delete_message(db: Session, message_id: str) -> bool:
        msg = AutomationCRUD.get_message(db, message_id)
        if not msg:
            return False
        db.delete(msg)
        db.commit()
        return True

    @staticmethod
    def get_logs(db: Session, automation_id: Optional[str] = None) -> List[models.AutomationLog]:
        q = db.query(models.AutomationLog)
        if automation_id:
            q = q.filter(models.AutomationLog.automation_id == automation_id)
        return q.order_by(models.AutomationLog.executed_at.desc()).all()


class TransactionalTemplateCRUD:
    @staticmethod
    def get_all(db: Session) -> List[models.TransactionalTemplate]:
        return db.query(models.TransactionalTemplate).order_by(models.TransactionalTemplate.created_at.desc()).all()

    @staticmethod
    def get_by_id(db: Session, template_id: str) -> Optional[models.TransactionalTemplate]:
        return db.query(models.TransactionalTemplate).filter(models.TransactionalTemplate.id == template_id).first()

    @staticmethod
    def create(db: Session, data: schemas.TransactionalTemplateCreate, created_by: Optional[str]) -> models.TransactionalTemplate:
        obj = models.TransactionalTemplate(
            name=data.name, subject=data.subject, content=data.content, created_by=created_by
        )
        db.add(obj)
        db.commit()
        db.refresh(obj)
        return obj

    @staticmethod
    def delete(db: Session, template_id: str) -> bool:
        obj = TransactionalTemplateCRUD.get_by_id(db, template_id)
        if not obj:
            return False
        db.delete(obj)
        db.commit()
        return True


class TransactionalLogCRUD:
    @staticmethod
    def get_email_logs(db: Session, limit: int = 100) -> List[models.TransactionalEmailLog]:
        return (
            db.query(models.TransactionalEmailLog)
            .order_by(models.TransactionalEmailLog.sent_at.desc())
            .limit(limit)
            .all()
        )

    @staticmethod
    def get_sms_logs(db: Session, limit: int = 100) -> List[models.TransactionalSMSLog]:
        return (
            db.query(models.TransactionalSMSLog)
            .order_by(models.TransactionalSMSLog.sent_at.desc())
            .limit(limit)
            .all()
        )

    @staticmethod
    def email_stats(db: Session) -> dict:
        from datetime import datetime, timedelta, timezone
        q = db.query(models.TransactionalEmailLog)
        total = q.count()
        delivered = q.filter(models.TransactionalEmailLog.status == models.TransactionalStatus.DELIVERED).count()
        failed = total - delivered
        opened = q.filter(models.TransactionalEmailLog.opened_at.isnot(None)).count()
        clicked = q.filter(models.TransactionalEmailLog.clicked_at.isnot(None)).count()
        last_24h = q.filter(models.TransactionalEmailLog.sent_at >= datetime.now(timezone.utc) - timedelta(hours=24)).count()
        return {
            "total_sent": total, "delivered": delivered, "bounced_or_failed": failed,
            "opened": opened, "clicked": clicked, "last_24h": last_24h,
        }

    @staticmethod
    def sms_stats(db: Session) -> dict:
        from datetime import datetime, timedelta, timezone
        q = db.query(models.TransactionalSMSLog)
        total = q.count()
        delivered = q.filter(models.TransactionalSMSLog.status == models.TransactionalStatus.DELIVERED).count()
        failed = total - delivered
        last_24h = q.filter(models.TransactionalSMSLog.sent_at >= datetime.now(timezone.utc) - timedelta(hours=24)).count()
        return {
            "total_sent": total, "delivered": delivered, "bounced_or_failed": failed,
            "opened": 0, "clicked": 0, "last_24h": last_24h,
        }
