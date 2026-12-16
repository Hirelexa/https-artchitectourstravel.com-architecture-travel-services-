"""SEO Management roles and permissions — Phase 5 (spec section 11).

Permissions (PERMISSIONS) and the four roles of the spec, seeded once as
system roles (their permissions can be edited, except Super Admin's):

    permission        Content Editor  SEO Manager  Publisher  Super Admin
    create content         yes            yes         yes         yes
    edit metadata          yes            yes         yes         yes
    preview                yes            yes         yes         yes
    approve content        no             yes         yes         yes
    publish                no             no          yes         yes
    manage redirects       no             yes         yes         yes
    rollback               no             no          yes         yes
    manage permissions     no             no          no          yes

A Super Admin can define more roles (Admin → SEO → Roles). Each Admin Portal
user has at most one SEO role (seo_user_roles); a Master User (role admin) is
always Super Admin, so nobody can lock the module out. Staff users without a
role have no access to SEO Management.

Enforced in the API (routers/v1/seo.py: ``need(permission)``), not only by
hiding buttons. Changing a published page changes the live website, so it
needs the publish permission.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from . import models
from .db_config import get_db
from .middleware.auth import normalize_role, require_staff

PERMISSIONS = {
    "create": "Create content",
    "edit": "Edit metadata and content",
    "preview": "Preview drafts",
    "approve": "Approve content / return for correction",
    "publish": "Publish, unpublish, archive (and edit live pages)",
    "redirects": "Manage redirects and robots.txt",
    "rollback": "Roll back to an earlier version",
    "permissions": "Manage roles and permissions",
}
SYSTEM_ROLES = {
    "content_editor": ("Content Editor", ["create", "edit", "preview"]),
    "seo_manager": ("SEO Manager", ["create", "edit", "preview", "approve", "redirects"]),
    "publisher": ("Publisher", ["create", "edit", "preview", "approve", "publish", "redirects", "rollback"]),
    "super_admin": ("Super Admin", list(PERMISSIONS)),
}
SUPER_ADMIN = "super_admin"


class AccessError(ValueError):
    pass


@dataclass
class SeoActor:
    """The signed-in user with their SEO role and permissions."""
    user: object
    role_key: Optional[str]
    role_name: Optional[str]
    permissions: set = field(default_factory=set)

    @property
    def user_id(self) -> Optional[str]:
        return getattr(self.user, "id", None)

    @property
    def name(self) -> str:
        u = self.user
        return (getattr(u, "full_name", None) or getattr(u, "email", None) or getattr(u, "id", None) or "?")

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def seed_roles(db: Session) -> int:
    """Create the system roles that are missing (never overwrites edits)."""
    added = 0
    for key, (name, perms) in SYSTEM_ROLES.items():
        if db.query(models.SeoRole).filter(models.SeoRole.key == key).first() is None:
            db.add(models.SeoRole(key=key, name=name, permissions=list(perms), system=True))
            added += 1
    if added:
        db.commit()
    return added


def _role(db: Session, key: str) -> Optional[models.SeoRole]:
    return db.query(models.SeoRole).filter(models.SeoRole.key == key).first()


def actor_for(db: Session, user) -> SeoActor:
    if normalize_role(getattr(user, "role", None)) == "admin":
        return SeoActor(user, SUPER_ADMIN, SYSTEM_ROLES[SUPER_ADMIN][0], set(PERMISSIONS))
    link = db.query(models.SeoUserRole).filter(models.SeoUserRole.user_id == getattr(user, "id", None)).first()
    if link is None:
        return SeoActor(user, None, None, set())
    role = _role(db, link.role_key)
    if role is None:
        return SeoActor(user, None, None, set())
    perms = set(PERMISSIONS) if role.key == SUPER_ADMIN else {p for p in (role.permissions or []) if p in PERMISSIONS}
    return SeoActor(user, role.key, role.name, perms)


# ─────────────────────────────────────────────────────────── FastAPI dependencies

def seo_actor(user=Depends(require_staff), db: Session = Depends(get_db)) -> SeoActor:
    """Any SEO role (view)."""
    actor = actor_for(db, user)
    if not actor.permissions:
        raise HTTPException(status_code=403, detail="You have no SEO role. A Super Admin can give you one in Admin → SEO → Roles.")
    return actor


def need(permission: str):
    if permission not in PERMISSIONS:
        raise ValueError(permission)

    def check(actor: SeoActor = Depends(seo_actor)) -> SeoActor:
        if not actor.can(permission):
            raise HTTPException(status_code=403, detail=f"Your SEO role ({actor.role_name}) cannot: {PERMISSIONS[permission].lower()}.")
        return actor
    return check


# ─────────────────────────────────────────────────────────── administration

def list_roles(db: Session) -> list:
    seed_roles(db)
    counts = {}
    for (key,) in db.query(models.SeoUserRole.role_key).all():
        counts[key] = counts.get(key, 0) + 1
    order = list(SYSTEM_ROLES)
    rows = db.query(models.SeoRole).all()
    rows.sort(key=lambda r: (order.index(r.key) if r.key in order else len(order), r.name.lower()))
    return [{"key": r.key, "name": r.name, "permissions": list(PERMISSIONS) if r.key == SUPER_ADMIN else list(r.permissions or []),
             "system": bool(r.system), "users": counts.get(r.key, 0)} for r in rows]


def save_role(db: Session, data: dict, key: Optional[str] = None) -> models.SeoRole:
    name = str(data.get("name") or "").strip()
    if not name:
        raise AccessError("A role needs a name.")
    perms = [p for p in data.get("permissions") or [] if p in PERMISSIONS]
    unknown = [p for p in data.get("permissions") or [] if p not in PERMISSIONS]
    if unknown:
        raise AccessError(f"Unknown permission '{unknown[0]}'.")
    if key:
        role = _role(db, key)
        if role is None:
            raise AccessError("Role not found.")
        if role.key == SUPER_ADMIN and set(perms) != set(PERMISSIONS):
            raise AccessError("Super Admin always has every permission.")
    else:
        key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "role"
        base, n = key, 2
        while _role(db, key) is not None:
            key = f"{base}_{n}"
            n += 1
        role = models.SeoRole(key=key, system=False)
        db.add(role)
    role.name, role.permissions = name[:80], perms
    db.commit()
    db.refresh(role)
    return role


def delete_role(db: Session, key: str) -> None:
    role = _role(db, key)
    if role is None:
        raise AccessError("Role not found.")
    if role.system:
        raise AccessError("The roles of the spec cannot be deleted (their permissions can be changed).")
    if db.query(models.SeoUserRole).filter(models.SeoUserRole.role_key == key).count():
        raise AccessError("Users still have this role: give them another one first.")
    db.delete(role)
    db.commit()


def users_with_roles(db: Session) -> list:
    from .middleware.auth import STAFF_ROLES

    links = {r.user_id: r.role_key for r in db.query(models.SeoUserRole).all()}
    out = []
    for u in db.query(models.User).all():
        role = normalize_role(u.role)
        if role not in {normalize_role(r) for r in STAFF_ROLES} or not getattr(u, "is_active", True):
            continue
        master = role == "admin"
        out.append({"id": u.id, "name": u.full_name or u.email, "email": u.email, "master": master,
                    "role_key": SUPER_ADMIN if master else links.get(u.id)})
    out.sort(key=lambda r: (not r["master"], (r["name"] or "").lower()))
    return out


def assign(db: Session, user_id: str, role_key: Optional[str], by: Optional[str] = None) -> None:
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if user is None:
        raise AccessError("User not found.")
    if normalize_role(user.role) == "admin":
        raise AccessError("Master Users are always Super Admin.")
    link = db.query(models.SeoUserRole).filter(models.SeoUserRole.user_id == user_id).first()
    if not role_key:
        if link is not None:
            db.delete(link)
            db.commit()
        return
    if _role(db, role_key) is None:
        raise AccessError("Role not found.")
    if link is None:
        db.add(models.SeoUserRole(user_id=user_id, role_key=role_key, updated_by=by))
    else:
        link.role_key, link.updated_by = role_key, by
    db.commit()
