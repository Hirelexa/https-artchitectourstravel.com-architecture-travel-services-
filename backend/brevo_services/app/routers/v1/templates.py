from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud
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
