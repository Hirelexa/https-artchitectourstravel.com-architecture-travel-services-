from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional

from ...db_config import get_db
from ... import schemas
from ...crud import ResourceCRUD
from ...middleware.auth import get_current_user
from ...models import User

router = APIRouter()


@router.get("", response_model=List[schemas.ResourceResponse])
def list_resources(
    trip_id: Optional[str] = None,
    skip: int = 0,
    limit: int = 200,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return ResourceCRUD.get_all(db, trip_id=trip_id, skip=skip, limit=limit)


@router.post("", response_model=schemas.ResourceResponse, status_code=201)
def create_resource(
    data: schemas.ResourceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return ResourceCRUD.create(db, data.model_dump())


@router.get("/{resource_id}", response_model=schemas.ResourceResponse)
def get_resource(
    resource_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    resource = ResourceCRUD.get_by_id(db, resource_id)
    if not resource:
        raise HTTPException(status_code=404, detail="Resource not found")
    return resource


@router.put("/{resource_id}", response_model=schemas.ResourceResponse)
def update_resource(
    resource_id: str,
    data: schemas.ResourceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    resource = ResourceCRUD.get_by_id(db, resource_id)
    if not resource:
        raise HTTPException(status_code=404, detail="Resource not found")
    return ResourceCRUD.update(db, resource, data.model_dump(exclude_none=True))


@router.delete("/{resource_id}", status_code=204)
def delete_resource(
    resource_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    resource = ResourceCRUD.get_by_id(db, resource_id)
    if not resource:
        raise HTTPException(status_code=404, detail="Resource not found")
    ResourceCRUD.delete(db, resource)
