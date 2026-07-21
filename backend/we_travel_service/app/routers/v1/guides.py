from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from ...db_config import get_db
from ... import schemas
from ...crud import GuideCRUD
from ...services import GuideService
from ...middleware.auth import get_current_user, require_admin
from ...models import User

router = APIRouter()


@router.post("", response_model=schemas.GuideResponse, status_code=201)
def create_guide(
    data: schemas.GuideCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return GuideCRUD.create(db, data.model_dump())


@router.get("", response_model=List[schemas.GuideResponse])
def list_guides(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return GuideCRUD.get_all(db, skip=skip, limit=limit)


@router.get("/{guide_id}/assignments", response_model=List[schemas.GuideAssignmentResponse])
def get_guide_assignments(
    guide_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not GuideCRUD.get_by_id(db, guide_id):
        raise HTTPException(status_code=404, detail="Guide not found")
    return GuideCRUD.get_assignments(db, guide_id)


@router.put("/assignments/{assignment_id}", response_model=schemas.GuideAssignmentResponse)
def update_assignment_status(
    assignment_id: str,
    data: schemas.AssignmentStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return GuideService.update_assignment(db, assignment_id, data.status)
