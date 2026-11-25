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
    return CurrentUser(id=payload["sub"], role=str(payload.get("role") or ""))


def require_admin(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return current_user


# Admin Portal roles (same default set as we_travel_service STAFF_ROLES):
# Master user (admin) and Staff user (staff; legacy manager treated as staff).
STAFF_ROLES = {
    r.strip().lower()
    for r in os.getenv("STAFF_ROLES", "admin,manager,staff").split(",")
    if r.strip()
}


def require_staff(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if (current_user.role or "").lower() not in STAFF_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin Portal access required")
    return current_user
