import os
from dataclasses import dataclass

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from ..utils.security import decode_token

security = HTTPBearer()


@dataclass
class CurrentUser:
    id: str
    role: str


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> CurrentUser:
    payload = decode_token(credentials.credentials)
    if not payload or payload.get("type") != "access" or not payload.get("sub"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = CurrentUser(id=payload["sub"], role=str(payload.get("role") or ""))
    # cf261126 users (U3): every logged-in route here is part of the admin
    # panel (the public forms use /public without a login), so a customer,
    # guide or supplier token is refused even on read-only routes.
    if _role(user) not in STAFF_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin Portal access required")
    return user


# Admin Portal roles (same default set as we_travel_service STAFF_ROLES):
# Master user (admin) and Staff user (staff; legacy manager treated as staff).
STAFF_ROLES = {
    r.strip().lower()
    for r in os.getenv("STAFF_ROLES", "admin,manager,staff").split(",")
    if r.strip()
}


def _role(current_user: CurrentUser) -> str:
    role = (current_user.role or "").lower()
    return role.split(".", 1)[1] if role.startswith("userrole.") else role


def require_staff(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if _role(current_user) not in STAFF_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin Portal access required")
    return current_user


def require_master(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """Master User (role admin) only. Nothing in this service needs it today."""
    if _role(current_user) != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Master User access required")
    return current_user


# cf261126 users (U1): everything in this service is the admin panel's
# Database section (contacts, lists, segments, campaigns, newsletters, forms,
# automations), which Staff Users use as well as Master Users (client feedback
# 26/11). The routers' existing require_admin therefore accepts any Admin
# Portal role; use require_master for something only a Master may do.
# Customers, guides and suppliers are still refused.
require_admin = require_staff
