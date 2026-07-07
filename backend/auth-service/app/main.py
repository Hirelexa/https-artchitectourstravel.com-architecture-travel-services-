import os
import uuid
from dotenv import load_dotenv
load_dotenv()
from datetime import timedelta, datetime, timezone
from fastapi import FastAPI, Depends, HTTPException, status
from sqlalchemy.orm import Session
from backend.database import init_db, get_db, SessionLocal
from . import schemas, crud, security

app = FastAPI(title="Identity & Auth Service", version="1.0.0")

@app.on_event("startup")
def startup_event():
    # Setup database and schemas
    init_db()
    # Seed roles and permissions
    db = SessionLocal()
    try:
        crud.seed_roles_and_permissions(db)
    finally:
        db.close()

@app.post("/api/v1/auth/register", response_model=schemas.UserResponseSchema, status_code=status.HTTP_201_CREATED)
def register(user_data: schemas.UserRegisterSchema, db: Session = Depends(get_db)):
    db_user = crud.get_user_by_email(db, email=user_data.email)
    if db_user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")
    return crud.create_user(db=db, user_schema=user_data)

@app.post("/api/v1/auth/token", response_model=schemas.TokenResponseSchema)
def login(login_data: schemas.UserLoginSchema, db: Session = Depends(get_db)):
    user = crud.get_user_by_email(db, login_data.email)
    if not user or not security.verify_password(login_data.password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")
    
    # Extract roles and permissions
    roles = [r.name for r in user.roles]
    permissions = []
    for r in user.roles:
        for p in r.permissions:
            permissions.append(p.name)
    permissions = list(set(permissions)) # Deduplicate
    
    access_token = security.create_access_token(
        user_id=str(user.id),
        email=user.email,
        roles=roles,
        permissions=permissions
    )
    refresh_token = security.create_refresh_token(user_id=str(user.id))
    
    # Store refresh token in db
    expires_at = datetime.now(timezone.utc) + timedelta(days=security.REFRESH_TOKEN_EXPIRE_DAYS)
    crud.create_session(db, user.id, refresh_token, expires_at)
    
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "Bearer",
        "expires_in": security.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    }

@app.post("/api/v1/auth/refresh", response_model=schemas.TokenResponseSchema)
def refresh(refresh_token: str, db: Session = Depends(get_db)):
    payload = security.decode_token(refresh_token)
    if not payload or payload.get("type") != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")
    
    db_session = crud.get_session_by_token(db, refresh_token)
    if not db_session or db_session.expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Expired or missing session")
        
    user = crud.get_user(db, db_session.user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
        
    # Re-generate tokens
    roles = [r.name for r in user.roles]
    permissions = []
    for r in user.roles:
        for p in r.permissions:
            permissions.append(p.name)
    permissions = list(set(permissions))
    
    access_token = security.create_access_token(
        user_id=str(user.id),
        email=user.email,
        roles=roles,
        permissions=permissions
    )
    new_refresh_token = security.create_refresh_token(user_id=str(user.id))
    
    # Update refresh token in db (delete old, insert new)
    crud.delete_session(db, db_session)
    expires_at = datetime.now(timezone.utc) + timedelta(days=security.REFRESH_TOKEN_EXPIRE_DAYS)
    crud.create_session(db, user.id, new_refresh_token, expires_at)
    
    return {
        "access_token": access_token,
        "refresh_token": new_refresh_token,
        "token_type": "Bearer",
        "expires_in": security.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    }

@app.post("/api/v1/auth/logout")
def logout(refresh_token: str, db: Session = Depends(get_db)):
    db_session = crud.get_session_by_token(db, refresh_token)
    if db_session:
        crud.delete_session(db, db_session)
    return {"detail": "Successfully logged out"}

@app.get("/api/v1/auth/me", response_model=schemas.UserResponseSchema)
def get_me(token: str = Depends(security.decode_token), db: Session = Depends(get_db)):
    # Note: Gateway passes X-User-Id header, but this endpoint can also decode JWT directly when tested independently.
    if not token or not token.get("sub"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token details")
    
    user = crud.get_user(db, uuid.UUID(token["sub"]))
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user
