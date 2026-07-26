from typing import List
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, UploadFile, File

from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud, models, services, uploads_util
from ...middleware.auth import get_current_user, require_admin, CurrentUser

router = APIRouter()


@router.get("", response_model=List[schemas.CampaignResponse])
def list_campaigns(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.CampaignCRUD.get_all(db)


@router.post("", response_model=schemas.CampaignResponse, status_code=201)
def create_campaign(
    data: schemas.CampaignCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    if not data.list_id and not data.segment_id:
        raise HTTPException(status_code=400, detail="Either list_id or segment_id must be provided")
    if data.list_id and not crud.ContactListCRUD.get_by_id(db, data.list_id):
        raise HTTPException(status_code=400, detail="List not found")
    if data.segment_id:
        from ...segments_engine import PREDEFINED_RESOLVERS
        is_predefined = data.segment_id in PREDEFINED_RESOLVERS
        is_db_segment = db.query(models.Segment).filter(models.Segment.id == data.segment_id).first() is not None
        if not is_predefined and not is_db_segment:
            raise HTTPException(status_code=400, detail="Segment not found")
    if data.template_id and not crud.TemplateCRUD.get_by_id(db, data.template_id):
        raise HTTPException(status_code=400, detail="Template not found")
    return crud.CampaignCRUD.create(db, data)


@router.get("/{campaign_id}", response_model=schemas.CampaignResponse)
def get_campaign(
    campaign_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)
):
    campaign = crud.CampaignCRUD.get_by_id(db, campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign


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
    if campaign.status != models.CampaignStatus.DRAFT:
        raise HTTPException(status_code=400, detail="Only draft campaigns can be edited")
    return crud.CampaignCRUD.update(db, campaign_id, data)


@router.delete("/{campaign_id}", status_code=204)
def delete_campaign(
    campaign_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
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

    max_bytes = 20 * 1024 * 1024
    created = []
    for file in files:
        if file.content_type not in uploads_util.ALLOWED_TYPES:
            raise HTTPException(status_code=400, detail=f"File type '{file.content_type}' not allowed.")
        contents = await file.read()
        if len(contents) > max_bytes:
            raise HTTPException(status_code=413, detail=f"'{file.filename}' exceeds 20MB limit.")
        saved = uploads_util.save_upload(contents, file.filename or "attachment", file.content_type)
        att = crud.CampaignCRUD.add_attachment(db, campaign_id, saved["filename"], saved["url"])
        created.append(att)
    return created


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
    if campaign.status in (models.CampaignStatus.SENDING, models.CampaignStatus.SENT):
        raise HTTPException(status_code=400, detail=f"Campaign is already {campaign.status.value}")

    campaign.status = models.CampaignStatus.SENDING
    db.commit()
    db.refresh(campaign)

    background_tasks.add_task(services.send_campaign_emails, campaign.id)
    return campaign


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
        template_id=campaign.template_id,
        status=models.CampaignStatus.DRAFT,
        sent_count=0
    )
    db.add(new_campaign)
    db.commit()
    db.refresh(new_campaign)
    for att in campaign.attachments:
        new_att = models.CampaignAttachment(
            campaign_id=new_campaign.id,
            filename=att.filename,
            url=att.url
        )
        db.add(new_att)
    db.commit()
    db.refresh(new_campaign)
    return new_campaign
