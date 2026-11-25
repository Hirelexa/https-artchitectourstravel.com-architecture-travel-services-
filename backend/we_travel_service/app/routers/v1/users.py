import json

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import Any, Dict, List

from ...db_config import get_db
from ... import schemas
from ...crud import UserCRUD
from ...middleware.auth import get_current_user, require_admin
from ...models import User

from ...utils.security import hash_password

router = APIRouter()

# ── Per-user preferences (client feedback 26/11) ─────────────────────────────
# Any logged-in user reads/writes their OWN preferences object, e.g.
# {"dashboard": {...}, "contactsColumns": [...]}. Declared before the
# "/{user_id}" routes; those only match one path segment anyway.
_PREFERENCES_MAX_BYTES = 64 * 1024


@router.get("/me/preferences", response_model=Dict[str, Any])
def get_my_preferences(current_user: User = Depends(get_current_user)):
    prefs = current_user.preferences
    return dict(prefs) if isinstance(prefs, dict) else {}


@router.put("/me/preferences", response_model=Dict[str, Any])
def save_my_preferences(
    patch: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Merges ``patch`` into the stored object by top-level key (a key sent
    as null is removed) and returns the full object."""
    current = current_user.preferences if isinstance(current_user.preferences, dict) else {}
    merged = dict(current)
    for key, value in patch.items():
        if not isinstance(key, str) or not key or len(key) > 64:
            raise HTTPException(status_code=400, detail="Preference keys must be 1-64 characters")
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    if len(json.dumps(merged, default=str)) > _PREFERENCES_MAX_BYTES:
        raise HTTPException(status_code=400, detail="Preferences are too large")
    current_user.preferences = merged  # new object, so the JSON change is tracked
    db.commit()
    db.refresh(current_user)
    return dict(current_user.preferences or {})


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
