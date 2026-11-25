from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, UploadFile, File, Header

from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud, models, services, uploads_util, task_dispatch
from ...middleware.auth import get_current_user, require_admin, CurrentUser

router = APIRouter()

_EDITABLE_STATUSES = (models.CampaignStatus.DRAFT, models.CampaignStatus.SCHEDULED)
_RETRYABLE_STATUSES = (models.CampaignStatus.FAILED, models.CampaignStatus.PARTIAL)


def _to_campaign_response(db: Session, obj: models.Campaign) -> schemas.CampaignResponse:
    item = schemas.CampaignResponse.model_validate(obj)
    sent, failed = services.campaign_counts(db, obj.id)
    item.recipient_count = sent
    item.sent_count = sent
    item.failed_count = failed
    item.is_stuck = services.is_campaign_stuck(obj)
    return item


def _validate_target(db: Session, list_id: Optional[str], segment_id: Optional[str]) -> None:
    if not list_id and not segment_id:
        raise HTTPException(status_code=400, detail="Either list_id or segment_id must be provided")
    if list_id and not crud.ContactListCRUD.get_by_id(db, list_id):
        raise HTTPException(status_code=400, detail="List not found")
    if segment_id:
        from ...segments_engine import PREDEFINED_RESOLVERS
        is_predefined = segment_id in PREDEFINED_RESOLVERS
        is_db_segment = db.query(models.Segment).filter(models.Segment.id == segment_id).first() is not None
        if not is_predefined and not is_db_segment:
            raise HTTPException(status_code=400, detail="Segment not found")


def _ensure_sendable(db: Session, campaign: models.Campaign) -> None:
    """Checks done BEFORE a campaign is queued, so the admin gets a clear
    error instead of a campaign that silently "sends" nothing."""
    services.refresh_campaign_content(db, campaign)
    if not (campaign.content or "").strip():
        raise HTTPException(status_code=400, detail=services.EMPTY_BODY_MESSAGE)
    if not services.resolve_campaign_audience(db, campaign):
        raise HTTPException(status_code=400, detail=services.EMPTY_AUDIENCE_MESSAGE)
    if not services.smtp_configured():
        raise HTTPException(status_code=400, detail=services.SMTP_NOT_CONFIGURED_MESSAGE)


def _start_sending(db: Session, campaign: models.Campaign, background_tasks: BackgroundTasks) -> models.Campaign:
    now = datetime.now(timezone.utc)
    campaign.status = models.CampaignStatus.SENDING
    campaign.last_error = None
    campaign.send_started_at = now
    campaign.last_progress_at = now
    db.commit()
    db.refresh(campaign)
    # Exactly one executor: a Celery worker if one answers a ping, otherwise
    # this process (see task_dispatch — .delay() with no worker used to leave
    # the campaign stuck in "sending" forever).
    task_dispatch.dispatch_campaign_send(campaign.id, background_tasks)
    return campaign


@router.get("", response_model=List[schemas.CampaignResponse])
def list_campaigns(
    lang: Optional[str] = None,
    accept_language: Optional[str] = Header(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    # Names and subjects are written by the admin team and are returned as
    # written: they used to be machine-translated per request (slow, and the
    # translation was saved back on edit). `lang` is accepted and ignored.
    return [_to_campaign_response(db, c) for c in crud.CampaignCRUD.get_all(db)]


@router.get("/settings")
def campaign_settings(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """What the campaign editor needs to show honest warnings: default
    sender, whether SMTP is configured, how sends will run and whether the
    scheduler (celery beat) has been seen recently."""
    from ...tracking_tokens import public_url_warning
    defaults = services.default_sender()
    return {
        "default_sender_name": defaults["name"],
        "default_sender_email": defaults["email"],
        "smtp_configured": services.smtp_configured(),
        "app_url_warning": public_url_warning(),
        "attachments_max_mb": services.ATTACHMENTS_MAX_MB,
        "stuck_after_minutes": int(services.STUCK_AFTER.total_seconds() // 60),
        **task_dispatch.worker_status(),
        "scheduler_last_seen": task_dispatch.scheduler_last_seen(),
    }


@router.post("", response_model=schemas.CampaignResponse, status_code=201)
def create_campaign(
    data: schemas.CampaignCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    _validate_target(db, data.list_id, data.segment_id)
    if data.template_id and not crud.TemplateCRUD.get_by_id(db, data.template_id):
        raise HTTPException(status_code=400, detail="Template not found")
    if not data.template_id and not (data.content or "").strip():
        raise HTTPException(status_code=400, detail=services.EMPTY_BODY_MESSAGE)
    return _to_campaign_response(db, crud.CampaignCRUD.create(db, data))


@router.get("/{campaign_id}", response_model=schemas.CampaignResponse)
def get_campaign(
    campaign_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)
):
    campaign = crud.CampaignCRUD.get_by_id(db, campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return _to_campaign_response(db, campaign)


@router.get("/{campaign_id}/recipients", response_model=List[schemas.CampaignRecipientResponse])
def get_campaign_recipients(
    campaign_id: str,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    if not crud.CampaignCRUD.get_by_id(db, campaign_id):
        raise HTTPException(status_code=404, detail="Campaign not found")
    return crud.CampaignCRUD.get_recipients(db, campaign_id, skip=skip, limit=limit)


@router.put("/{campaign_id}", response_model=schemas.CampaignResponse)
def update_campaign(
    campaign_id: str,
    data: schemas.CampaignUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    campaign = crud.CampaignCRUD.get_by_id(db, campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if campaign.status not in _EDITABLE_STATUSES:
        raise HTTPException(status_code=400, detail="Only draft or scheduled campaigns can be edited")
    changes = data.model_dump(exclude_unset=True)
    if "list_id" in changes or "segment_id" in changes:
        _validate_target(
            db,
            changes.get("list_id", campaign.list_id),
            changes.get("segment_id", campaign.segment_id),
        )
    template_id = changes.get("template_id", campaign.template_id)
    if template_id and not crud.TemplateCRUD.get_by_id(db, template_id):
        raise HTTPException(status_code=400, detail="Template not found")
    content = changes.get("content", campaign.content)
    if not template_id and not (content or "").strip():
        raise HTTPException(status_code=400, detail=services.EMPTY_BODY_MESSAGE)
    return _to_campaign_response(db, crud.CampaignCRUD.update(db, campaign_id, data))


@router.post("/{campaign_id}/schedule", response_model=schemas.CampaignResponse)
def schedule_campaign(
    campaign_id: str,
    data: schemas.CampaignScheduleRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Scheduled campaigns are sent by the celery-beat sweep
    (tasks.dispatch_scheduled_campaigns, every minute). The audience is
    checked again at send time (a list can still grow until then)."""
    campaign = crud.CampaignCRUD.get_by_id(db, campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if campaign.status not in _EDITABLE_STATUSES + (models.CampaignStatus.PAUSED,):
        raise HTTPException(status_code=400, detail="Only draft, scheduled or paused campaigns can be (re)scheduled")
    services.refresh_campaign_content(db, campaign)
    if not (campaign.content or "").strip():
        raise HTTPException(status_code=400, detail=services.EMPTY_BODY_MESSAGE)
    campaign.scheduled_at = data.scheduled_at
    campaign.status = models.CampaignStatus.SCHEDULED
    campaign.last_error = None
    db.commit()
    db.refresh(campaign)
    return _to_campaign_response(db, campaign)


@router.post("/{campaign_id}/pause", response_model=schemas.CampaignResponse)
def pause_campaign(
    campaign_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    campaign = crud.CampaignCRUD.get_by_id(db, campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if campaign.status != models.CampaignStatus.SCHEDULED:
        raise HTTPException(status_code=400, detail="Only a scheduled campaign can be paused")
    campaign.status = models.CampaignStatus.PAUSED
    db.commit()
    db.refresh(campaign)
    return _to_campaign_response(db, campaign)


@router.post("/{campaign_id}/cancel", response_model=schemas.CampaignResponse)
def cancel_campaign(
    campaign_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    campaign = crud.CampaignCRUD.get_by_id(db, campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if campaign.status not in (models.CampaignStatus.SCHEDULED, models.CampaignStatus.PAUSED):
        raise HTTPException(status_code=400, detail="Only a scheduled or paused campaign can be cancelled")
    campaign.status = models.CampaignStatus.CANCELLED
    db.commit()
    db.refresh(campaign)
    return _to_campaign_response(db, campaign)


@router.delete("/{campaign_id}", status_code=204)
def delete_campaign(
    campaign_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    campaign = crud.CampaignCRUD.get_by_id(db, campaign_id)
    if campaign and campaign.status == models.CampaignStatus.SENDING and not services.is_campaign_stuck(campaign):
        raise HTTPException(status_code=400, detail="This campaign is being sent right now. Wait until it finishes.")
    if not crud.CampaignCRUD.delete(db, campaign_id):
        raise HTTPException(status_code=404, detail="Campaign not found")


@router.post("/{campaign_id}/attachments", response_model=List[schemas.CampaignAttachmentResponse], status_code=201)
async def upload_campaign_attachments(
    campaign_id: str,
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    campaign = crud.CampaignCRUD.get_by_id(db, campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if campaign.status not in _EDITABLE_STATUSES + (models.CampaignStatus.PAUSED,):
        raise HTTPException(status_code=400, detail="Attachments can only be added to draft or scheduled campaigns")

    # Attachments are sent to EVERY recipient, so they share one total limit.
    max_bytes = int(services.ATTACHMENTS_MAX_MB * 1024 * 1024)
    created = []
    for file in files:
        if file.content_type not in uploads_util.ALLOWED_TYPES:
            raise HTTPException(status_code=400, detail=f"File type '{file.content_type}' not allowed.")
        contents = await file.read()
        if len(contents) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"'{file.filename}' is larger than {services.ATTACHMENTS_MAX_MB:g} MB (the limit for all attachments of a campaign).",
            )
        saved = uploads_util.save_upload(contents, file.filename or "attachment", file.content_type)
        # Keep the original file name: it is the name recipients see.
        att = crud.CampaignCRUD.add_attachment(db, campaign_id, file.filename or saved["filename"], saved["url"])
        created.append(att)
    return created


@router.delete("/{campaign_id}/attachments/{attachment_id}", status_code=204)
def delete_campaign_attachment(
    campaign_id: str,
    attachment_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    att = db.query(models.CampaignAttachment).filter(
        models.CampaignAttachment.id == attachment_id,
        models.CampaignAttachment.campaign_id == campaign_id,
    ).first()
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found")
    db.delete(att)
    db.commit()


@router.post("/{campaign_id}/send", response_model=schemas.CampaignResponse)
def send_campaign(
    campaign_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    campaign = crud.CampaignCRUD.get_by_id(db, campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if campaign.status in (
        models.CampaignStatus.SENDING, models.CampaignStatus.SENT, models.CampaignStatus.CANCELLED,
        models.CampaignStatus.PARTIAL,
    ):
        hint = " Use Retry to re-send to the failed recipients." if campaign.status == models.CampaignStatus.PARTIAL else ""
        raise HTTPException(status_code=400, detail=f"Campaign is already {campaign.status.value}.{hint}")
    _ensure_sendable(db, campaign)
    return _to_campaign_response(db, _start_sending(db, campaign, background_tasks))


@router.post("/{campaign_id}/retry", response_model=schemas.CampaignResponse)
def retry_campaign(
    campaign_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Re-sends a FAILED / PARTIAL campaign, or one stuck in "sending" with no
    progress for 15+ minutes. Contacts it was already sent to are skipped."""
    campaign = crud.CampaignCRUD.get_by_id(db, campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if campaign.status not in _RETRYABLE_STATUSES and not services.is_campaign_stuck(campaign):
        raise HTTPException(
            status_code=400,
            detail="Only failed, partially sent or stuck campaigns can be retried",
        )
    _ensure_sendable(db, campaign)
    return _to_campaign_response(db, _start_sending(db, campaign, background_tasks))


@router.post("/{campaign_id}/duplicate", response_model=schemas.CampaignResponse, status_code=201)
def duplicate_campaign(
    campaign_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    campaign = db.query(models.Campaign).filter(models.Campaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    new_campaign = models.Campaign(
        name=f"{campaign.name} (Copy)",
        subject=campaign.subject,
        content=campaign.content,
        list_id=campaign.list_id,
        segment_id=campaign.segment_id,
        template_id=campaign.template_id,
        sender=campaign.sender,
        sender_name=campaign.sender_name,
        sender_email=campaign.sender_email,
        reply_to_email=campaign.reply_to_email,
        preview_text=campaign.preview_text,
        created_by=current_user.id,
        status=models.CampaignStatus.DRAFT,
        sent_count=0,
        failed_count=0,
    )
    db.add(new_campaign)
    db.commit()
    db.refresh(new_campaign)
    for att in campaign.attachments:
        db.add(models.CampaignAttachment(campaign_id=new_campaign.id, filename=att.filename, url=att.url))
    db.commit()
    db.refresh(new_campaign)
    return _to_campaign_response(db, new_campaign)
