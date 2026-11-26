import csv
import io
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, File, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud, models, services, automation_bus
from ...identity import ensure_form_extra_fields, resolve_or_create_contact, save_form_data
from ...contact_fields import normalize_key
from ...middleware.auth import get_current_user, require_admin, require_master, require_staff, CurrentUser

router = APIRouter()


# ════════════════════════════════════════
#  FOLDERS — admin can create/delete
# ════════════════════════════════════════
@router.get("/folders", response_model=List[schemas.ContactFolderResponse])
def list_folders(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.ContactFolderCRUD.get_all(db)


@router.post("/folders", response_model=schemas.ContactFolderResponse, status_code=201)
def create_folder(
    data: schemas.ContactFolderCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    return crud.ContactFolderCRUD.create(db, data, created_by=current_user.id)


@router.put("/folders/{folder_id}", response_model=schemas.ContactFolderResponse)
def update_folder(
    folder_id: str,
    data: schemas.ContactFolderCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    folder = crud.ContactFolderCRUD.update(db, folder_id, data)
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")
    return folder


@router.delete("/folders/{folder_id}", status_code=204)
def delete_folder(
    folder_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    try:
        deleted = crud.ContactFolderCRUD.delete(db, folder_id)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail="Folder contains a list that's still used by a campaign — delete or reassign that campaign first",
        )
    if not deleted:
        raise HTTPException(status_code=404, detail="Folder not found")


# ════════════════════════════════════════
#  ATTRIBUTES — admin can create/delete
# ════════════════════════════════════════
@router.get("/attributes", response_model=List[schemas.ContactAttributeResponse])
def list_attributes(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    # cf261126 contact-data: the inquiry fields the backend writes (last
    # inquiry type/message/date, package type, duration) are registered once,
    # so they can be picked in forms and shown as Contacts columns.
    try:
        ensure_form_extra_fields(db)
        db.commit()
    except Exception:  # noqa: BLE001 - listing must work even if this fails
        db.rollback()
    return crud.ContactAttributeCRUD.get_all(db)


@router.post("/attributes", response_model=schemas.ContactAttributeResponse, status_code=201)
def create_attribute(
    data: schemas.ContactAttributeCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_staff),
):
    # Client feedback 26/11: a new concept can be added to the general
    # contact database by any Admin Portal user (key validated as snake_case
    # by the schema; must be unique, also against real contact columns).
    if crud.ContactAttributeCRUD.get_by_name(db, data.name):
        raise HTTPException(status_code=409, detail=f"A contact field with the key '{data.name}' already exists")
    reserved = {c.name for c in models.Contact.__table__.columns} - set(schemas.CONTACT_FIELD_COLUMNS)
    if data.name in reserved:
        raise HTTPException(status_code=400, detail=f"'{data.name}' is reserved by the contact record; choose another key")
    if data.maps_to_column and data.maps_to_column != data.name:
        raise HTTPException(status_code=400, detail="maps_to_column must equal the field key")
    try:
        return crud.ContactAttributeCRUD.create(db, data, created_by=current_user.id)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"A contact field with the key '{data.name}' already exists")


@router.put("/attributes/{attribute_id}", response_model=schemas.ContactAttributeResponse)
def update_attribute(
    attribute_id: str,
    data: schemas.ContactAttributeUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_staff),
):
    attr = crud.ContactAttributeCRUD.get_by_id(db, attribute_id)
    if not attr:
        raise HTTPException(status_code=404, detail="Attribute not found")
    if data.maps_to_column and data.maps_to_column != attr.name and not attr.is_system:
        raise HTTPException(status_code=400, detail="maps_to_column must equal the field key")
    return crud.ContactAttributeCRUD.update(db, attr, data)


@router.delete("/attributes/{attribute_id}", status_code=204)
def delete_attribute(
    attribute_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_master)
):
    # Deleting a field hides its values on every contact: Master User only
    # (phase 0 contract). Staff can add and edit fields.
    attr = crud.ContactAttributeCRUD.get_by_id(db, attribute_id)
    if not attr:
        raise HTTPException(status_code=404, detail="Attribute not found")
    if attr.is_system:
        raise HTTPException(status_code=400, detail="Standard contact fields cannot be deleted")
    crud.ContactAttributeCRUD.delete(db, attribute_id)


# ════════════════════════════════════════
#  LISTS
# ════════════════════════════════════════
def _to_list_response(db: Session, obj) -> schemas.ContactListResponse:
    item = schemas.ContactListResponse.model_validate(obj)
    item.contact_count = crud.ContactListCRUD.contact_count(db, obj.id)
    return item


@router.get("/lists", response_model=List[schemas.ContactListResponse])
def list_lists(
    folder_id: Optional[str] = None,
    include_archived: bool = False,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    return [
        _to_list_response(db, l)
        for l in crud.ContactListCRUD.get_all(db, folder_id=folder_id, include_archived=include_archived)
    ]


@router.post("/lists", response_model=schemas.ContactListResponse, status_code=201)
def create_list(
    data: schemas.ContactListCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    return _to_list_response(db, crud.ContactListCRUD.create(db, data))


@router.put("/lists/{list_id}", response_model=schemas.ContactListResponse)
def update_list(
    list_id: str,
    data: schemas.ContactListUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    obj = crud.ContactListCRUD.update(db, list_id, data)
    if not obj:
        raise HTTPException(status_code=404, detail="List not found")
    return _to_list_response(db, obj)


@router.delete("/lists/{list_id}", status_code=204)
def delete_list(
    list_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    try:
        deleted = crud.ContactListCRUD.delete(db, list_id)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="List is still used by one or more campaigns")
    if not deleted:
        raise HTTPException(status_code=404, detail="List not found")


@router.post("/lists/{list_id}/archive", response_model=schemas.ContactListResponse)
def archive_list(
    list_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    obj = crud.ContactListCRUD.archive(db, list_id)
    if not obj:
        raise HTTPException(status_code=404, detail="List not found")
    return _to_list_response(db, obj)


@router.post("/lists/{list_id}/unarchive", response_model=schemas.ContactListResponse)
def unarchive_list(
    list_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    obj = crud.ContactListCRUD.unarchive(db, list_id)
    if not obj:
        raise HTTPException(status_code=404, detail="List not found")
    return _to_list_response(db, obj)


@router.get("/lists/{list_id}/membership-events", response_model=List[schemas.ListMembershipEventResponse])
def list_membership_events(
    list_id: str,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    return crud.ContactCRUD.get_list_membership_events(db, list_id=list_id, limit=limit)


@router.post("/lists/{list_id}/members/bulk", response_model=schemas.BulkAddMembersResponse)
def add_members_bulk(
    list_id: str,
    data: schemas.BulkAddMembersRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    # NOTE: must stay registered before "/lists/{list_id}/members/{contact_id}" —
    # otherwise that route would swallow this one with contact_id="bulk".
    added, skipped = crud.ContactCRUD.add_to_list_bulk(db, data.contact_ids, list_id, actor_id=current_user.id)
    if added:
        for contact_id in data.contact_ids:
            automation_bus.emit(
                db, models.AutomationTriggerType.CONTACT_ADDED_TO_LIST, contact_id,
                background_tasks=background_tasks, list_id=list_id,
            )
    return schemas.BulkAddMembersResponse(added=added, skipped=skipped)


@router.delete("/lists/{list_id}/members/bulk", response_model=schemas.BulkAddMembersResponse)
def remove_members_bulk(
    list_id: str,
    data: schemas.BulkAddMembersRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    # NOTE: must stay registered before "/lists/{list_id}/members/{contact_id}" —
    # otherwise that route would swallow this one with contact_id="bulk".
    removed = sum(
        1 for contact_id in data.contact_ids
        if crud.ContactCRUD.remove_from_list(db, contact_id, list_id, actor_id=current_user.id)
    )
    return schemas.BulkAddMembersResponse(added=removed, skipped=len(data.contact_ids) - removed)


@router.post("/lists/{list_id}/members/{contact_id}", status_code=204)
def add_member(
    list_id: str,
    contact_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    crud.ContactCRUD.add_to_list(db, contact_id, list_id, actor_id=current_user.id)
    # Fire any automations set up to trigger when a contact joins this list.
    automation_bus.emit(
        db, models.AutomationTriggerType.CONTACT_ADDED_TO_LIST, contact_id,
        background_tasks=background_tasks, list_id=list_id,
    )


@router.delete("/lists/{list_id}/members/{contact_id}", status_code=204)
def remove_member(
    list_id: str,
    contact_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    crud.ContactCRUD.remove_from_list(db, contact_id, list_id, actor_id=current_user.id)
    automation_bus.emit(
        db, models.AutomationTriggerType.CONTACT_REMOVED_FROM_LIST, contact_id,
        background_tasks=background_tasks, list_id=list_id,
    )


# ════════════════════════════════════════
#  CONTACTS
#  NOTE: keep this section last — "" and "/{contact_id}" must not shadow the
#  more specific /folders, /attributes, /lists routes registered above.
# ════════════════════════════════════════
@router.get("", response_model=schemas.PaginatedContacts)
def list_contacts(
    skip: int = 0,
    limit: int = 50,
    list_id: Optional[str] = None,
    folder_id: Optional[str] = None,
    search: Optional[str] = None,
    status: Optional[str] = None,
    language: Optional[str] = None,
    client_type: Optional[str] = None,
    newsletter: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    items, total = crud.ContactCRUD.get_all(
        db, skip=skip, limit=limit, list_id=list_id, folder_id=folder_id, search=search,
        status=status, language=language, client_type=client_type, newsletter=newsletter,
    )
    return schemas.PaginatedContacts(items=items, total=total, skip=skip, limit=limit)


@router.post("", response_model=schemas.ContactResponse, status_code=201)
def create_contact(
    data: schemas.ContactCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    if crud.ContactCRUD.get_by_email(db, data.email):
        raise HTTPException(status_code=400, detail="Contact with this email already exists")
    c = crud.ContactCRUD.create(db, data)
    automation_bus.emit(db, models.AutomationTriggerType.CONTACT_CREATED, c.id, background_tasks=background_tasks)
    return c


_IMPORT_BASE_COLUMNS = {"email", "first_name", "last_name", "phone", "language", "country"}


@router.post("/import", response_model=schemas.ContactImportResult)
def import_contacts(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Bulk-import contacts from a CSV file. Expects an `email` column
    (required) and optionally `first_name`, `last_name`, `phone`, `language`,
    `country`, plus any contact-field column (address, city, interests,
    date_of_birth, ... or a custom field key). Dedupes by email via the same resolve_or_create_contact()
    every other entry point uses — an existing contact's blank fields are
    filled in, non-blank ones are left alone, nothing is deleted.

    Does NOT set marketing_opt_in — importing a list of past leads/contacts
    is not the same as those people having opted in to marketing email, so
    imported contacts start unsubscribed until they explicitly opt in
    (matches the "an inquiry/import is not automatically marketing consent"
    rule applied consistently across every entry point).
    """
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Expected a .csv file")

    raw = file.file.read().decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    if reader.fieldnames is None or "email" not in [f.strip().lower() for f in reader.fieldnames]:
        raise HTTPException(status_code=400, detail="CSV must include an 'email' column")

    created = updated = skipped = 0
    errors: List[str] = []
    MAX_ROWS = 20000

    for i, row in enumerate(reader):
        if i >= MAX_ROWS:
            errors.append(f"Import truncated at {MAX_ROWS} rows")
            break
        norm = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items() if k}
        email = norm.get("email")
        if not email:
            skipped += 1
            continue
        try:
            already_existed = crud.ContactCRUD.get_by_email(db, email) is not None
            resolved = resolve_or_create_contact(
                db,
                email,
                first_name=norm.get("first_name") or None,
                last_name=norm.get("last_name") or None,
                phone=norm.get("phone") or None,
                language=norm.get("language") or None,
                country=norm.get("country") or None,
                source="CSV Import",
                sync_we_travel=False,  # a bulk import is a marketing-list action, not a new CRM lead
            )
            # cf261126 contact-data: every other column is mapped through the
            # contact field dictionary (address, city, interests, date of
            # birth...); unknown columns are kept as attributes. Consent
            # columns are ignored: an import is never marketing consent.
            extra = {
                k: v for k, v in norm.items()
                if k not in _IMPORT_BASE_COLUMNS and normalize_key(k) != "marketing_opt_in"
            }
            if extra:
                save_form_data(db, resolved.contact, extra, source="CSV Import", context="CSV Import")
            db.commit()
            if already_existed:
                updated += 1
            else:
                created += 1
        except Exception as exc:
            db.rollback()
            skipped += 1
            errors.append(f"Row {i + 2} ({email}): {exc}")

    return schemas.ContactImportResult(created=created, updated=updated, skipped=skipped, errors=errors[:50])


@router.get("/export")
def export_contacts(
    list_id: Optional[str] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Streams contacts as CSV, paging through the DB rather than loading
    everything into memory at once. Capped at MAX_ROWS so an accidental
    export on a very large table can't exhaust memory or hang the request."""
    MAX_ROWS = 50000
    PAGE_SIZE = 500

    def generate():
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "email", "first_name", "last_name", "phone", "country", "language",
            "status", "marketing_opt_in", "tags", "created_at",
        ])
        yield buf.getvalue()

        skip = 0
        exported = 0
        while exported < MAX_ROWS:
            buf.seek(0); buf.truncate(0)
            items, total = crud.ContactCRUD.get_all(
                db, skip=skip, limit=min(PAGE_SIZE, MAX_ROWS - exported), list_id=list_id, status=status,
            )
            if not items:
                break
            for c in items:
                writer.writerow([
                    c.email, c.first_name or "", c.last_name or "", c.phone or "",
                    c.country or "", c.language or "", c.status.value if c.status else "",
                    c.marketing_opt_in, ",".join(c.tags or []),
                    c.created_at.isoformat() if c.created_at else "",
                ])
            yield buf.getvalue()
            exported += len(items)
            skip += len(items)
            if skip >= total:
                break

    return StreamingResponse(
        generate(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=contacts_export.csv"},
    )


@router.get("/{contact_id}/timeline", response_model=List[schemas.ContactTimelineEvent])
def get_contact_timeline(
    contact_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)
):
    """Unified activity timeline (plan Step 15/21) — merges the marketing
    side (brevo.contact_activity, automation logs, campaign engagement) with
    the CRM side (we_travel.activity_logs) and booking activity, via the
    contact's we_travel_contact_id link (identity.py). No new event bus
    beyond what already exists on each side; this is read-only aggregation."""
    from datetime import datetime, timezone
    from sqlalchemy import text
    contact = crud.ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    events = []

    # cf261126 contacts-ui: the record's own creation is a real event (it
    # replaces the hardcoded "Contact created by ..." entry in the admin UI).
    attrs = contact.attributes if isinstance(contact.attributes, dict) else {}
    if contact.created_at:
        events.append({
            "source": "contact", "event_type": "contact_created",
            "detail": {"source": attrs.get("source") or contact.consent_source},
            "created_at": contact.created_at,
        })

    activity_seen = set()
    for a in db.query(models.ContactActivity).filter(models.ContactActivity.contact_id == contact_id).all():
        detail = a.detail if isinstance(a.detail, dict) else {}
        if a.event_type in ("campaign_opened", "campaign_clicked") and detail.get("campaign_id"):
            activity_seen.add((a.event_type, detail.get("campaign_id")))
        events.append({"source": "marketing", "event_type": a.event_type, "detail": detail, "created_at": a.created_at})

    automation_names = {}
    for log in (
        db.query(models.AutomationLog).filter(models.AutomationLog.contact_id == contact_id)
        .order_by(models.AutomationLog.executed_at.desc()).limit(200).all()
    ):
        if log.automation_id not in automation_names:
            automation = db.query(models.Automation).filter(models.Automation.id == log.automation_id).first()
            automation_names[log.automation_id] = automation.name if automation else None
        events.append({
            "source": "automation", "event_type": f"automation_{log.status.value}",
            "detail": {
                "automation_id": log.automation_id,
                "automation_name": automation_names[log.automation_id],
                "detail": log.detail,
            },
            "created_at": log.executed_at,
        })

    campaign_names = {}
    for r in db.query(models.CampaignRecipient).filter(models.CampaignRecipient.contact_id == contact_id).all():
        if r.campaign_id not in campaign_names:
            campaign = db.query(models.Campaign).filter(models.Campaign.id == r.campaign_id).first()
            campaign_names[r.campaign_id] = campaign.name if campaign else None
        base = {"campaign_id": r.campaign_id, "campaign_name": campaign_names[r.campaign_id]}
        if r.sent_at:
            events.append({"source": "campaign", "event_type": "campaign_sent", "detail": dict(base), "created_at": r.sent_at})
        # Opens/clicks are also logged in contact_activity by the tracking
        # endpoints; only fall back to the recipient row when that is missing.
        if r.opened_at and ("campaign_opened", r.campaign_id) not in activity_seen:
            events.append({"source": "campaign", "event_type": "campaign_opened", "detail": dict(base), "created_at": r.opened_at})
        if r.clicked_at and ("campaign_clicked", r.campaign_id) not in activity_seen:
            events.append({"source": "campaign", "event_type": "campaign_clicked", "detail": dict(base), "created_at": r.clicked_at})

    if contact.we_travel_contact_id:
        try:
            for type_, desc, created_at in db.execute(
                text("SELECT type, description, created_at FROM we_travel.activity_logs WHERE contact_id = :cid"),
                {"cid": contact.we_travel_contact_id},
            ).fetchall():
                type_str = type_.value if hasattr(type_, "value") else type_
                events.append({"source": "crm", "event_type": str(type_str), "detail": {"description": desc}, "created_at": created_at})
        except Exception as cross_schema_err:
            db.rollback()
            print(f"[Timeline] CRM activity read failed for contact {contact_id}: {cross_schema_err}")

    # Bookings are matched by the customer's email, so they don't depend on
    # the CRM link being set.
    try:
        for booking_id, status, total_price, trip_title, departure, created_at in db.execute(
            text(
                "SELECT b.id, b.status, b.total_price, tr.title, t.departure_date, b.created_at "
                "FROM we_travel.bookings b "
                "JOIN we_travel.users u ON u.id = b.customer_id "
                "LEFT JOIN we_travel.tours t ON t.id = b.tour_id "
                "LEFT JOIN we_travel.trips tr ON tr.id = t.trip_id "
                "WHERE lower(u.email) = lower(:email)"
            ),
            {"email": contact.email},
        ).fetchall():
            status_str = str(status.value if hasattr(status, "value") else (status or "unknown")).lower()
            events.append({
                "source": "booking", "event_type": f"booking_{status_str}",
                "detail": {
                    "booking_id": booking_id,
                    "status": status_str,
                    "total_price": float(total_price) if total_price is not None else None,
                    "trip_title": trip_title,
                    "departure_date": departure.isoformat() if hasattr(departure, "isoformat") else departure,
                },
                "created_at": created_at,
            })
    except Exception as cross_schema_err:
        db.rollback()
        print(f"[Timeline] Booking read failed for contact {contact_id}: {cross_schema_err}")

    # Rows without a timestamp can't be placed on a timeline; naive timestamps
    # (e.g. from a column created without a time zone) are taken as UTC so the
    # sort never mixes naive and aware datetimes.
    def _aware(value):
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    events = [dict(e, created_at=_aware(e["created_at"])) for e in events if isinstance(e.get("created_at"), datetime)]
    events.sort(key=lambda e: e["created_at"], reverse=True)
    return events


@router.get("/{contact_id}", response_model=schemas.ContactResponse)
def get_contact(
    contact_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)
):
    contact = crud.ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    return contact


@router.post("/{contact_id}/consent", response_model=schemas.ContactResponse)
def record_marketing_consent(
    contact_id: str,
    data: schemas.ContactConsentRecord,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_staff),
):
    """A Staff or Master User records that this person agreed to receive
    marketing emails (by phone, in person, on a paper form...). Sets
    marketing_opt_in, consent_at and consent_source, subscribes the contact
    and logs a contact_activity row. Only for people who really agreed."""
    from datetime import datetime, timezone

    contact = crud.ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    if contact.marketing_opt_in and contact.status == models.ContactStatus.SUBSCRIBED:
        return contact
    note = data.note.strip()
    if len(note) < 3:
        raise HTTPException(status_code=400, detail="Say how and when the person agreed to receive marketing emails")
    source = f"Recorded by staff user {current_user.id}: {note}"[:500]
    was_unsubscribed = contact.unsubscribed_at is not None
    contact.marketing_opt_in = True
    contact.consent_at = datetime.now(timezone.utc)
    contact.consent_source = source
    contact.status = models.ContactStatus.SUBSCRIBED
    contact.unsubscribed_at = None
    db.add(models.ContactActivity(
        contact_id=contact.id,
        event_type="resubscribed" if was_unsubscribed else "subscribed",
        detail={"source": source, "recorded_by": current_user.id},
    ))
    db.commit()
    db.refresh(contact)
    return contact


@router.put("/{contact_id}", response_model=schemas.ContactResponse)
def update_contact(
    contact_id: str,
    data: schemas.ContactUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    # cf261126 contact-data: `attributes` is MERGED into the stored object by
    # key, so a screen that edits a few fields never wipes the others. A key
    # sent as null, "" or [] is removed (that is how a value is cleared).
    if data.attributes is not None:
        existing = crud.ContactCRUD.get_by_id(db, contact_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Contact not found")
        merged = dict(existing.attributes or {})
        for key, value in data.attributes.items():
            if value is None or value == [] or (isinstance(value, str) and not value.strip()):
                merged.pop(key, None)
            else:
                merged[key] = value
        data = data.model_copy(update={"attributes": merged})
    contact = crud.ContactCRUD.update(db, contact_id, data)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    automation_bus.emit(db, models.AutomationTriggerType.CONTACT_UPDATED, contact.id, background_tasks=background_tasks)
    return contact


@router.delete("/{contact_id}", status_code=204)
def delete_contact(
    contact_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    if not crud.ContactCRUD.delete(db, contact_id):
        raise HTTPException(status_code=404, detail="Contact not found")


# ════════════════════════════════════════
#  EXTERNAL DATA — admin-entered (passport etc.), always updates the Contact
# ════════════════════════════════════════
@router.get("/{contact_id}/external-data", response_model=Optional[schemas.ContactExternalDataResponse])
def get_external_data(
    contact_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    if not crud.ContactCRUD.get_by_id(db, contact_id):
        raise HTTPException(status_code=404, detail="Contact not found")
    return crud.ContactExternalDataCRUD.get_by_contact(db, contact_id)


@router.put("/{contact_id}/external-data", response_model=schemas.ContactExternalDataResponse)
def upsert_external_data(
    contact_id: str,
    data: schemas.ContactExternalDataUpsert,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    if not crud.ContactCRUD.get_by_id(db, contact_id):
        raise HTTPException(status_code=404, detail="Contact not found")
    return crud.ContactExternalDataCRUD.upsert(db, contact_id, data, added_by=current_user.id)


# ════════════════════════════════════════
#  MESSAGES — inquiry reply conversation thread
# ════════════════════════════════════════
@router.get("/{contact_id}/messages", response_model=List[schemas.ContactMessageResponse])
def get_messages(
    contact_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)
):
    if not crud.ContactCRUD.get_by_id(db, contact_id):
        raise HTTPException(status_code=404, detail="Contact not found")
    return crud.ContactMessageCRUD.get_thread(db, contact_id)


@router.post("/{contact_id}/messages", response_model=schemas.ContactMessageResponse, status_code=201)
def send_message(
    contact_id: str,
    data: schemas.ContactMessageCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    contact = crud.ContactCRUD.get_by_id(db, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    msg = crud.ContactMessageCRUD.add_outbound(db, contact_id, data, created_by=current_user.id)
    if not data.already_sent:
        services.send_email(contact.email, data.subject or "Re: your inquiry", data.body)
    return msg
