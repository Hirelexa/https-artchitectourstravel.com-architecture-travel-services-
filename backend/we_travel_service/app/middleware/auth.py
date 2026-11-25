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
    """Master User only (role ``admin``). Same as ``require_master``."""
    role_str = (current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role or "")).lower()
    if role_str != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return current_user


# cf261126 users: the Admin Portal has two permission levels (client feedback
# 26/11). "admin" is shown as "Master User"; "staff" (and the legacy
# "manager", migrated to "staff" at startup) as "Staff User".
require_master = require_admin


def require_roles(*allowed_roles):
    def checker(current_user: User = Depends(get_current_user)) -> User:
        # Legacy "manager" is a Staff User now: a route open to managers is
        # open to staff, and a not-yet-migrated manager counts as staff.
        user_role_str = normalize_role(current_user.role)
        allowed_str = [normalize_role(r) for r in allowed_roles]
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


def normalize_role(role) -> str:
    """Role string with the legacy "manager" folded into "staff"."""
    value = (role.value if hasattr(role, "value") else str(role or "")).lower()
    if value.startswith("userrole."):  # str() of a plain Enum member
        value = value.split(".", 1)[1]
    return "staff" if value == "manager" else value


def is_staff_user(user) -> bool:
    """Admin Portal user: Master User (admin) or Staff User (staff / manager)."""
    return bool(user) and bool(getattr(user, "is_active", True)) and _role_of(user) in STAFF_ROLES


def is_master_user(user) -> bool:
    """Master User (role admin): Users, Site Settings writes, Email
    Templates and Payment methods."""
    return bool(user) and bool(getattr(user, "is_active", True)) and _role_of(user) == "admin"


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


# cf261126 users (U3): customers / guides / suppliers must not read admin data
# just because they hold a valid login. The public websites read a few of
# these routers anonymously (trip pages, CMS pages/forms/posts, site reviews,
# site stats, the shared-itinerary page), so an anonymous read is passed on to
# the endpoint, which decides as before (public endpoints answer, endpoints
# that need a login still return 401). A read that carries a token, and every
# write, needs an Admin Portal (staff) login.
def _user_from_credentials(credentials, db: Session):
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Login required")
    payload = decode_token(credentials.credentials)
    if not payload or payload.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    return db.query(User).filter(User.id == payload.get("sub")).first()


def staff_for_admin_api(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_optional),
    db: Session = Depends(get_db),
) -> None:
    """Router-level guard for the admin API (replaces ``staff_for_writes``):
    anonymous reads pass through, everything else needs a staff login."""
    if "/webhook" in request.url.path:
        return None
    if not credentials and request.method.upper() in _READ_METHODS:
        return None
    user = _user_from_credentials(credentials, db)
    if not is_staff_user(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin Portal access required")
    return None


def staff_read_master_write(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_optional),
    db: Session = Depends(get_db),
) -> None:
    """Router-level guard for Site Settings: any staff login reads (other
    admin pages read the booking / reviews settings), only a Master User
    writes."""
    user = _user_from_credentials(credentials, db)
    if request.method.upper() in _READ_METHODS:
        if not is_staff_user(user):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin Portal access required")
        return None
    if not is_master_user(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Master User access required")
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
