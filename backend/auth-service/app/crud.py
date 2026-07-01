from datetime import datetime, timedelta
import uuid
from typing import Optional, List
from sqlalchemy.orm import Session
from sqlalchemy.future import select
from . import models, schemas, security

def get_user(db: Session, user_id: uuid.UUID) -> Optional[models.User]:
    return db.query(models.User).filter(models.User.id == user_id).first()

def get_user_by_email(db: Session, email: str) -> Optional[models.User]:
    return db.query(models.User).filter(models.User.email == email).first()

def create_user(db: Session, user_schema: schemas.UserRegisterSchema) -> models.User:
    hashed_password = security.get_password_hash(user_schema.password)
    db_user = models.User(
        email=user_schema.email,
        hashed_password=hashed_password,
        first_name=user_schema.first_name,
        last_name=user_schema.last_name,
        is_active=True,
        is_verified=False
    )
    db.add(db_user)
    
    # Assign default "customer" role
    customer_role = db.query(models.Role).filter(models.Role.name == "customer").first()
    if customer_role:
        db_user.roles.append(customer_role)
        
    db.commit()
    db.refresh(db_user)
    return db_user

def create_session(db: Session, user_id: uuid.UUID, refresh_token: str, expires_at: datetime) -> models.Session:
    db_session = models.Session(
        user_id=user_id,
        refresh_token=refresh_token,
        expires_at=expires_at
    )
    db.add(db_session)
    db.commit()
    db.refresh(db_session)
    return db_session

def get_session_by_token(db: Session, token: str) -> Optional[models.Session]:
    return db.query(models.Session).filter(models.Session.refresh_token == token).first()

def delete_session(db: Session, session: models.Session):
    db.delete(session)
    db.commit()

def seed_roles_and_permissions(db: Session):
    # Base Permissions list
    permissions_data = [
        {"name": "bookings:create", "description": "Allows creating bookings"},
        {"name": "bookings:read", "description": "Allows viewing bookings"},
        {"name": "bookings:cancel", "description": "Allows cancelling bookings"},
        {"name": "trips:create", "description": "Allows creating trips"},
        {"name": "trips:read", "description": "Allows viewing trips"},
        {"name": "trips:edit", "description": "Allows editing trips"},
        {"name": "crm:read", "description": "Allows viewing customer details"},
        {"name": "operations:view", "description": "Allows viewing operations details"},
        {"name": "operations:assign", "description": "Allows assigning guides to departures"},
    ]
    
    db_permissions = {}
    for p in permissions_data:
        db_perm = db.query(models.Permission).filter(models.Permission.name == p["name"]).first()
        if not db_perm:
            db_perm = models.Permission(name=p["name"], description=p["description"])
            db.add(db_perm)
            db.commit()
            db.refresh(db_perm)
        db_permissions[p["name"]] = db_perm

    # Base Roles list
    roles_data = [
        {
            "name": "admin",
            "description": "Administrator with full access",
            "permissions": list(db_permissions.keys())
        },
        {
            "name": "customer",
            "description": "Registered customer",
            "permissions": ["bookings:create", "bookings:read", "bookings:cancel", "trips:read"]
        },
        {
            "name": "guide",
            "description": "Tour guide",
            "permissions": ["trips:read", "operations:view"]
        },
        {
            "name": "supplier",
            "description": "Vendor or supplier",
            "permissions": ["trips:read", "operations:view"]
        }
    ]

    for r in roles_data:
        db_role = db.query(models.Role).filter(models.Role.name == r["name"]).first()
        if not db_role:
            db_role = models.Role(name=r["name"], description=r["description"])
            db.add(db_role)
            db.commit()
            db.refresh(db_role)
        
        # Link permissions to role
        for p_name in r["permissions"]:
            perm = db_permissions[p_name]
            if perm not in db_role.permissions:
                db_role.permissions.append(perm)
        db.commit()
