import os

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from typing import Optional
from ..db_config import get_db
from ..utils.security import decode_token
from ..models import User, UserRole

security = HTTPBearer()
security_optional = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    token = credentials.credentials
    payload = decode_token(token)
    if not payload or payload.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = db.query(User).filter(User.id == payload.get("sub")).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive"
        )
    return user


def get_optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_optional),
    db: Session = Depends(get_db),
) -> Optional[User]:
    if not credentials:
        return None
    token = credentials.credentials
    payload = decode_token(token)
    if not payload or payload.get("type") != "access":
        return None
    user = db.query(User).filter(User.id == payload.get("sub")).first()
    if not user or not user.is_active:
        return None
    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    role_str = (current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role or "")).lower()
    if role_str != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return current_user


def require_roles(*allowed_roles):
    def checker(current_user: User = Depends(get_current_user)) -> User:
        user_role_str = (current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role or "")).lower()
        allowed_str = [(r.value if hasattr(r, "value") else str(r)).lower() for r in allowed_roles]
        if user_role_str != "admin" and user_role_str not in allowed_str:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions for this account module"
            )
        return current_user
    return checker



# ── Staff-only writes (client feedback 27/10 B1) ─────────────────────────────
# Admin Portal accounts have one of these roles; customer / guide / supplier
# accounts (e.g. created by guest checkout or the traveller portal) must never
# be able to change site content or admin data, even with a valid login.
STAFF_ROLES = {
    r.strip().lower()
    for r in os.getenv("STAFF_ROLES", "admin,manager,staff").split(",")
    if r.strip()
}
_READ_METHODS = {"GET", "HEAD", "OPTIONS"}


def _role_of(user) -> str:
    role = getattr(user, "role", None)
    return (role.value if hasattr(role, "value") else str(role or "")).lower()


def is_staff_user(user) -> bool:
    return bool(user) and bool(getattr(user, "is_active", True)) and _role_of(user) in STAFF_ROLES


def require_staff(current_user: User = Depends(get_current_user)) -> User:
    if not is_staff_user(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin Portal access required")
    return current_user


def staff_for_writes(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_optional),
    db: Session = Depends(get_db),
) -> None:
    """Router-level guard: reads stay as they are, every write (POST, PUT,
    PATCH, DELETE) needs an Admin Portal login."""
    if request.method.upper() in _READ_METHODS:
        return None
    # Payment-provider webhooks are signed by the provider, not logged in.
    if "/webhook" in request.url.path:
        return None
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Login required")
    payload = decode_token(credentials.credentials)
    if not payload or payload.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = db.query(User).filter(User.id == payload.get("sub")).first()
    if not is_staff_user(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin Portal access required")
    return None


def staff_user_from_authorization(authorization: Optional[str]):
    """For services mounted in the same process (tours_service, trip-service):
    the staff user behind an "Authorization: Bearer <we_travel token>" header,
    or None. Opens its own short-lived session."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    payload = decode_token(authorization.split(" ", 1)[1].strip())
    if not payload or payload.get("type") != "access":
        return None
    from ..db_config import SessionLocal

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == payload.get("sub")).first()
        return user if is_staff_user(user) else None
    finally:
        db.close()
