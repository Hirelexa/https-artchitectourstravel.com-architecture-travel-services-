from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas, crud
from ...middleware.auth import get_current_user, require_admin, CurrentUser

router = APIRouter()


@router.get("", response_model=List[schemas.FormResponse])
def list_forms(db: Session = Depends(get_db), current_user: CurrentUser = Depends(get_current_user)):
    return crud.FormCRUD.get_all(db)


@router.post("", response_model=schemas.FormResponse, status_code=201)
def create_form(
    data: schemas.FormCreate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    return crud.FormCRUD.create(db, data, created_by=current_user.id)


@router.delete("/{form_id}", status_code=204)
def delete_form(
    form_id: str, db: Session = Depends(get_db), current_user: CurrentUser = Depends(require_admin)
):
    if not crud.FormCRUD.delete(db, form_id):
        raise HTTPException(status_code=404, detail="Form not found")
