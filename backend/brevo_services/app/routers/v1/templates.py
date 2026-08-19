from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud, models
from ...middleware.auth import get_current_user, require_admin, CurrentUser

router = APIRouter()


@router.get("", response_model=List[schemas.TemplateResponse])
def list_templates(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.TemplateCRUD.get_all(db)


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
