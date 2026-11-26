from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas
from ...services import AuthService, PasswordResetService
from ...crud import SessionCRUD
from ...middleware.auth import get_current_user
from ...models import User
from ... import staff_invites
from ...utils.security import hash_password

router = APIRouter()


@router.post("/register", response_model=schemas.UserResponse, status_code=status.HTTP_201_CREATED)
def register(data: schemas.UserRegister, db: Session = Depends(get_db)):
    return AuthService.register(db, data)


@router.post("/login", response_model=schemas.TokenResponse)
def login(data: schemas.UserLogin, db: Session = Depends(get_db)):
    tokens = AuthService.login(db, data)
    # cf261126 users: someone who set a password another way (e.g. forgot
    # password) is no longer a pending invitation.
    user = db.query(User).filter(User.email == data.email).first()
    if user is not None and getattr(user, "invite_pending", False):
        user.invite_pending = False
        db.commit()
    return tokens


@router.post("/refresh", response_model=schemas.TokenResponse)
def refresh(data: schemas.RefreshTokenRequest, db: Session = Depends(get_db)):
    return AuthService.refresh_token(db, data.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(data: schemas.RefreshTokenRequest, db: Session = Depends(get_db)):
    SessionCRUD.delete(db, data.refresh_token)


@router.get("/me", response_model=schemas.UserResponse)
def me(current_user: User = Depends(get_current_user)):
    return current_user


@router.post("/forgot-password", status_code=status.HTTP_204_NO_CONTENT)
def forgot_password(data: schemas.ForgotPasswordRequest, db: Session = Depends(get_db)):
    PasswordResetService.request_reset(db, data.email)


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(data: schemas.ResetPasswordRequest, db: Session = Depends(get_db)):
    PasswordResetService.reset_password(db, data.token, data.new_password)


# ── cf261126 users (U5): accept an invitation from a Master User ─────────────
# Public: the signed, single-use invite token is the credential.
class InviteTokenRequest(BaseModel):
    token: str


class AcceptInviteRequest(BaseModel):
    token: str
    password: str


class InviteInfoResponse(BaseModel):
    email: str
    full_name: Optional[str] = None
    role: str
    role_label: str


@router.post("/invite-info", response_model=InviteInfoResponse)
def invite_info(data: InviteTokenRequest, db: Session = Depends(get_db)):
    """Who the invitation is for, so the page can greet them (400 if the
    link is invalid, expired or already used)."""
    user = staff_invites.user_from_invite_token(db, data.token)
    role = staff_invites.role_value(user.role)
    return InviteInfoResponse(
        email=user.email,
        full_name=user.full_name,
        role=role,
        role_label=staff_invites.ROLE_LABELS.get(role, "Staff User"),
    )


@router.post("/accept-invite")
def accept_invite(data: AcceptInviteRequest, db: Session = Depends(get_db)):
    """Sets the invited user's password. The link stops working afterwards."""
    if len(data.password or "") < staff_invites.MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"The password must have at least {staff_invites.MIN_PASSWORD_LENGTH} characters",
        )
    user = staff_invites.user_from_invite_token(db, data.token)
    user.hashed_password = hash_password(data.password)
    user.invite_pending = False
    db.commit()
    return {"email": user.email, "accepted_at": datetime.now(timezone.utc).isoformat()}
