from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud, services
from ...middleware.auth import get_current_user, require_admin, CurrentUser

router = APIRouter()


# ════════════════════════════════════════
#  EMAIL — real-time, statistics, logs, templates
# ════════════════════════════════════════
@router.get("/email/realtime", response_model=List[schemas.TransactionalEmailLogResponse])
def email_realtime(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.TransactionalLogCRUD.get_email_logs(db, limit=20)


@router.get("/email/statistics", response_model=schemas.TransactionalStats)
def email_statistics(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.TransactionalLogCRUD.email_stats(db)


@router.get("/email/logs", response_model=List[schemas.TransactionalEmailLogResponse])
def email_logs(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.TransactionalLogCRUD.get_email_logs(db, limit=200)


@router.get("/email/templates", response_model=List[schemas.TransactionalTemplateResponse])
def list_email_templates(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.TransactionalTemplateCRUD.get_all(db)


@router.post("/email/templates", response_model=schemas.TransactionalTemplateResponse, status_code=201)
def create_email_template(
    data: schemas.TransactionalTemplateCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    return crud.TransactionalTemplateCRUD.create(db, data, created_by=current_user.id)


@router.delete("/email/templates/{template_id}", status_code=204)
def delete_email_template(
    template_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    try:
        deleted = crud.TransactionalTemplateCRUD.delete(db, template_id)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Template is still referenced by past transactional sends")
    if not deleted:
        raise HTTPException(status_code=404, detail="Template not found")


@router.post("/email/send", response_model=List[schemas.TransactionalEmailLogResponse], status_code=201)
def send_transactional_email(
    data: schemas.TransactionalEmailSendRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    recipients = list(data.to_emails or [])
    if data.to_email:
        recipients.append(data.to_email)
    recipients = list(dict.fromkeys(recipients))  # dedupe, keep order
    if not recipients:
        raise HTTPException(status_code=400, detail="to_email or to_emails required")

    subject = data.subject
    content = data.content
    if data.template_id:
        template = crud.TransactionalTemplateCRUD.get_by_id(db, data.template_id)
        if not template:
            raise HTTPException(status_code=400, detail="Template not found")
        subject = subject or template.subject
        content = content or template.content
    if not subject or not content:
        raise HTTPException(status_code=400, detail="subject/content (or template_id) required")

    sender = {"name": data.sender_name, "email": data.sender_email} if data.sender_email else None
    reply_to = {"name": data.reply_to_name, "email": data.reply_to_email} if data.reply_to_email else None
    attachments = [a.model_dump() for a in data.attachments] if data.attachments else None

    return [
        services.send_transactional_email(
            db, recipient, subject, content, template_id=data.template_id,
            sender=sender, reply_to=reply_to, attachments=attachments,
            scheduled_at=data.scheduled_at,
        )
        for recipient in recipients
    ]


# ════════════════════════════════════════
#  SMS — real-time, statistics, logs
# ════════════════════════════════════════
@router.get("/sms/realtime", response_model=List[schemas.TransactionalSMSLogResponse])
def sms_realtime(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.TransactionalLogCRUD.get_sms_logs(db, limit=20)


@router.get("/sms/statistics", response_model=schemas.TransactionalStats)
def sms_statistics(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.TransactionalLogCRUD.sms_stats(db)


@router.get("/sms/logs", response_model=List[schemas.TransactionalSMSLogResponse])
def sms_logs(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.TransactionalLogCRUD.get_sms_logs(db, limit=200)


@router.post("/sms/send", response_model=schemas.TransactionalSMSLogResponse, status_code=201)
def send_transactional_sms(
    data: schemas.TransactionalSMSSendRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    return services.send_transactional_sms(db, data.to_phone, data.message)
