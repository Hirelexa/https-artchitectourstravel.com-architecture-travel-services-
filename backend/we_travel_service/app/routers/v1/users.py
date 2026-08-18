from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from ...db_config import get_db
from ... import schemas
from ...crud import UserCRUD
from ...middleware.auth import require_admin
from ...models import User

from ...utils.security import hash_password

router = APIRouter()


@router.post("", response_model=schemas.UserResponse, status_code=201)
def create_user(
    data: schemas.UserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    existing_user = UserCRUD.get_by_email(db, data.email)
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    hashed = hash_password(data.password)
    full_name = data.full_name or " ".join(filter(None, [data.first_name, data.last_name])) or None
    user = User(
        email=data.email,
        hashed_password=hashed,
        role=data.role,
        full_name=full_name,
        first_name=data.first_name,
        last_name=data.last_name,
        phone=data.phone,
        country=data.country,
        job_title=data.job_title,
        is_active=data.is_active
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.get("", response_model=List[schemas.UserResponse])
def list_users(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return UserCRUD.get_all(db, skip=skip, limit=limit)


@router.get("/{user_id}", response_model=schemas.UserResponse)
def get_user(
    user_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user = UserCRUD.get_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.put("/{user_id}", response_model=schemas.UserResponse)
def update_user(
    user_id: str,
    data: schemas.UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user = UserCRUD.get_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    updates = data.model_dump(exclude_none=True)
    if ("first_name" in updates or "last_name" in updates) and "full_name" not in updates:
        first = updates.get("first_name", user.first_name)
        last = updates.get("last_name", user.last_name)
        updates["full_name"] = " ".join(filter(None, [first, last])) or None
    return UserCRUD.update(db, user, updates)


@router.delete("/{user_id}", status_code=204)
def delete_user(
    user_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")
    user = UserCRUD.get_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    UserCRUD.delete(db, user)
