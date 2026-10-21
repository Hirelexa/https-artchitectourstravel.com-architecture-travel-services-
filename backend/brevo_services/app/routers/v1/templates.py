from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Header
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud, models
from ...email_service import EmailService
from ...middleware.auth import get_current_user, require_admin, CurrentUser

router = APIRouter()


@router.get("", response_model=List[schemas.TemplateResponse])
def list_templates(
    include_archived: bool = False,
    lang: Optional[str] = None,
    accept_language: Optional[str] = Header(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    templates = crud.TemplateCRUD.get_all(db, include_archived=include_archived)
    target_lang = lang or accept_language
    if target_lang and target_lang.strip().lower() not in ("en", "eng"):
        from ...translator import translate_text
        res = []
        for t in templates:
            t_copy = schemas.TemplateResponse.model_validate(t)
            t_copy.name = translate_text(t.name, target_lang) or t.name
            t_copy.description = translate_text(t.description, target_lang) if t.description else None
            t_copy.subject = translate_text(t.subject, target_lang) or t.subject
            res.append(t_copy)
        return res
    return templates


@router.post("/{template_id}/archive", response_model=schemas.TemplateResponse)
def archive_template(
    template_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    obj = crud.TemplateCRUD.archive(db, template_id)
    if not obj:
        raise HTTPException(status_code=404, detail="Template not found")
    return obj


@router.post("/{template_id}/unarchive", response_model=schemas.TemplateResponse)
def unarchive_template(
    template_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    obj = crud.TemplateCRUD.unarchive(db, template_id)
    if not obj:
        raise HTTPException(status_code=404, detail="Template not found")
    return obj


@router.get("/{template_id}/preview", response_model=schemas.TemplatePreviewResponse)
def preview_template(
    template_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Renders the template with sample variables filled in so an admin can
    see how {{tokens}} resolve without sending anything."""
    template = crud.TemplateCRUD.get_by_id(db, template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    from ...services import render_template
    sample = {
        "first_name": "Alex", "last_name": "Traveler", "email": "alex@example.com",
        "trip_name": "Sample Trip", "destination": "Sample Destination",
        "booking_reference": "SAMPLE-0000", "company_name": "Artchitectours",
    }
    subject, content = render_template(template.subject, template.content, sample)
    return schemas.TemplatePreviewResponse(subject=subject, content=content)


@router.post("/{template_id}/test-send", status_code=202)
def test_send_template(
    template_id: str,
    data: schemas.TemplateTestSendRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    template = crud.TemplateCRUD.get_by_id(db, template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    from ...services import render_template
    subject, content = render_template(template.subject, template.content, data.variables)
    ok = EmailService.send_test(data.to_email, f"[TEST] {subject}", content)
    if not ok:
        raise HTTPException(status_code=502, detail="Test send failed — check SMTP configuration")
    return {"status": "sent"}


@router.post("", response_model=schemas.TemplateResponse, status_code=201)
def create_template(
    data: schemas.TemplateCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    return crud.TemplateCRUD.create(db, data, created_by=current_user.id)


@router.delete("/{template_id}", status_code=204)
def delete_template(
    template_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    try:
        deleted = crud.TemplateCRUD.delete(db, template_id)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Template is still used by one or more campaigns")
    if not deleted:
        raise HTTPException(status_code=404, detail="Template not found or is a built-in predefined template")


@router.put("/{template_id}", response_model=schemas.TemplateResponse)
def update_template(
    template_id: str,
    data: schemas.TemplateCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    template = db.query(models.Template).filter(models.Template.id == template_id).first()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    if template.is_predefined:
        raise HTTPException(status_code=400, detail="Cannot edit predefined template")
    template.name = data.name
    template.description = data.description
    template.subject = data.subject
    template.content = data.content
    if data.thumbnail:
        template.thumbnail = data.thumbnail
    db.commit()
    db.refresh(template)
    return template


@router.post("/{template_id}/duplicate", response_model=schemas.TemplateResponse, status_code=201)
def duplicate_template(
    template_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    template = db.query(models.Template).filter(models.Template.id == template_id).first()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    new_template = models.Template(
        name=f"{template.name} (Copy)",
        description=template.description,
        subject=template.subject,
        content=template.content,
        thumbnail=template.thumbnail,
        is_predefined=False,
        created_by=current_user.id
    )
    db.add(new_template)
    db.commit()
    db.refresh(new_template)
    return new_template


from fastapi import UploadFile, File
from ...uploads_util import save_upload

@router.post("/upload", status_code=200)
def upload_file(
    file: UploadFile = File(...),
    current_user: CurrentUser = Depends(require_admin)
):
    contents = file.file.read()
    res = save_upload(contents, file.filename, file.content_type)
    return res
