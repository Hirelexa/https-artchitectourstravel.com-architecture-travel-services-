import json
from datetime import datetime

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session
from typing import Any, Dict, List, Literal, Optional

from ...db_config import get_db
from ... import schemas
from ...crud import UserCRUD
from ...middleware.auth import get_current_user, require_admin
from ...models import User, UserRole
from ... import staff_invites

from ...utils.security import hash_password

router = APIRouter()

# ── cf261126 users: Admin Portal users only, two permission levels ───────────
# The Users page manages Artchitectours staff: "admin" is shown as Master User,
# "staff" as Staff User (a legacy "manager" is stored as "staff"). Customers,
# guides and suppliers are never listed here and can't be given these roles.
_ASSIGNABLE_ROLES = {"admin": UserRole.ADMIN, "staff": UserRole.STAFF, "manager": UserRole.STAFF}


def _assignable_role(role) -> UserRole:
    value = staff_invites.role_value(role)
    if value not in _ASSIGNABLE_ROLES:
        raise HTTPException(status_code=422, detail="Role must be Master User (admin) or Staff User (staff)")
    return _ASSIGNABLE_ROLES[value]


class StaffUserResponse(schemas.UserResponse):
    invite_pending: Optional[bool] = False

    @classmethod
    def of(cls, user: User) -> "StaffUserResponse":
        out = cls.model_validate(user)
        out.invite_pending = bool(getattr(user, "invite_pending", False))
        return out


class UserInviteRequest(BaseModel):
    email: EmailStr
    role: Literal["admin", "staff"] = "staff"
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    job_title: Optional[str] = None


class UserInviteResponse(BaseModel):
    user: StaffUserResponse
    email_sent: bool
    # Only when the email could not be sent: the Master copies it to the person.
    invite_link: Optional[str] = None
    expires_at: datetime


def _issue_invite(user: User, request: Request, inviter: User) -> UserInviteResponse:
    token, expires_at = staff_invites.create_invite_token(user)
    link = staff_invites.invite_link(token, request.headers.get("origin"))
    sent = staff_invites.send_invite_email(user, link, inviter.full_name or inviter.email)
    return UserInviteResponse(
        user=StaffUserResponse.of(user),
        email_sent=sent,
        invite_link=None if sent else link,
        expires_at=expires_at,
    )


def _guard_last_master(db: Session, user: User, *, demoting: bool = False, deactivating: bool = False, deleting: bool = False):
    """Never leave the panel without an active Master User."""
    if staff_invites.role_value(user.role) != "admin" or not user.is_active:
        return
    if (demoting or deactivating or deleting) and UserCRUD.count_active_masters(db, exclude_id=user.id) == 0:
        raise HTTPException(status_code=400, detail="At least one active Master User is required")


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


@router.post("", response_model=StaffUserResponse, status_code=201)
def create_user(
    data: schemas.UserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Kept for API compatibility; the Users page invites instead (POST /users/invite)."""
    role = _assignable_role(data.role)
    existing_user = UserCRUD.get_by_email(db, data.email)
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered")
    if len(data.password or "") < staff_invites.MIN_PASSWORD_LENGTH:
        raise HTTPException(status_code=422, detail=f"The password must have at least {staff_invites.MIN_PASSWORD_LENGTH} characters")

    hashed = hash_password(data.password)
    full_name = data.full_name or " ".join(filter(None, [data.first_name, data.last_name])) or None
    user = User(
        email=data.email,
        hashed_password=hashed,
        role=role,
        full_name=full_name,
        first_name=data.first_name,
        last_name=data.last_name,
        phone=data.phone,
        country=data.country,
        job_title=data.job_title,
        is_active=data.is_active,
        invite_pending=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return StaffUserResponse.of(user)


@router.post("/invite", response_model=UserInviteResponse, status_code=201)
def invite_user(
    data: UserInviteRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Master User only: creates the account with a role and no usable
    password, then emails a set-password link (72 h). When email isn't
    configured (or the send fails) the link is returned instead."""
    email = data.email.strip().lower()
    existing = UserCRUD.get_by_email(db, email) or UserCRUD.get_by_email(db, data.email)
    if existing and staff_invites.role_value(existing.role) in ("admin", "staff"):
        raise HTTPException(status_code=400, detail="This person already has an Admin Portal account")
    if existing:
        # Never turn a customer / guide / supplier login into staff access.
        raise HTTPException(status_code=400, detail="This email belongs to a customer, guide or supplier account; use another email address")
    first = (data.first_name or "").strip() or None
    last = (data.last_name or "").strip() or None
    user = User(
        email=email,
        hashed_password=staff_invites.unusable_password_hash(),
        role=_assignable_role(data.role),
        first_name=first,
        last_name=last,
        full_name=" ".join(filter(None, [first, last])) or None,
        phone=(data.phone or "").strip() or None,
        job_title=(data.job_title or "").strip() or None,
        is_active=True,
        invite_pending=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _issue_invite(user, request, current_user)


@router.post("/{user_id}/invite", response_model=UserInviteResponse)
def resend_invite(
    user_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Sends a new invitation to a user who hasn't set a password yet. Older
    links stop working (the unusable password is regenerated)."""
    user = UserCRUD.get_by_id(db, user_id)
    if not user or staff_invites.role_value(user.role) not in ("admin", "staff"):
        raise HTTPException(status_code=404, detail="User not found")
    if not user.invite_pending:
        raise HTTPException(status_code=400, detail="This user has already set a password")
    user.hashed_password = staff_invites.unusable_password_hash()
    user.is_active = True
    db.commit()
    db.refresh(user)
    return _issue_invite(user, request, current_user)


@router.get("")
def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    search: Optional[str] = Query(None, max_length=200),
    envelope: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Admin Portal users only (Master and Staff Users), oldest first.
    envelope=true returns {items, total, skip, limit}; otherwise a plain
    list, as before."""
    items = [StaffUserResponse.of(u) for u in UserCRUD.get_staff(db, skip=skip, limit=limit, search=search)]
    if not envelope:
        return items
    return {"items": items, "total": UserCRUD.count_staff(db, search=search), "skip": skip, "limit": limit}


@router.get("/{user_id}", response_model=StaffUserResponse)
def get_user(
    user_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user = UserCRUD.get_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return StaffUserResponse.of(user)


@router.put("/{user_id}", response_model=StaffUserResponse)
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
    if "role" in updates:
        updates["role"] = _assignable_role(updates["role"])
    if "email" in updates:
        other = UserCRUD.get_by_email(db, updates["email"])
        if other and other.id != user.id:
            raise HTTPException(status_code=400, detail="Email already registered")
    demoting = "role" in updates and updates["role"] != UserRole.ADMIN
    deactivating = updates.get("is_active") is False
    if user.id == current_user.id and (demoting or deactivating):
        raise HTTPException(status_code=400, detail="You cannot remove your own Master User access")
    _guard_last_master(db, user, demoting=demoting, deactivating=deactivating)
    if ("first_name" in updates or "last_name" in updates) and "full_name" not in updates:
        first = updates.get("first_name", user.first_name)
        last = updates.get("last_name", user.last_name)
        updates["full_name"] = " ".join(filter(None, [first, last])) or None
    return StaffUserResponse.of(UserCRUD.update(db, user, updates))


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
    _guard_last_master(db, user, deleting=True)
    UserCRUD.delete(db, user)
