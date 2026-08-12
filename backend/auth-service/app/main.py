import os
import uuid
from dotenv import load_dotenv
load_dotenv()
from datetime import timedelta, datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from backend.database import get_db
from . import schemas, crud, security

router = APIRouter()

def seed_initial_data(db: Session):
    crud.seed_roles_and_permissions(db)

import random
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

otp_store = {}

def send_otp_email(to_email: str, otp_code: str):
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASS", "")
    smtp_from = os.getenv("SMTP_FROM", smtp_user or "info@hirelexa.com")
    
    subject = "Your Verification Code — Artchitectours"
    body = f"Hello,\n\nYour verification code is: {otp_code}\n\nThis code will expire in 10 minutes.\n\nThank you,\nArtchitectours Team"
    
    msg = MIMEMultipart()
    msg["From"] = smtp_from
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))
    
    try:
        if smtp_user and smtp_pass:
            server = smtplib.SMTP(smtp_host, smtp_port, timeout=10)
            server.starttls()
            server.login(smtp_user, smtp_pass)
            server.sendmail(smtp_from, [to_email], msg.as_string())
            server.quit()
            print(f"[OTP] Sent verification email to {to_email}")
        else:
            print(f"[OTP DEV FALLBACK] OTP for {to_email} is {otp_code}")
    except Exception as err:
        print(f"[OTP ERROR] Failed to send email via SMTP ({err}). OTP for {to_email} is {otp_code}")

@router.post("/api/v1/auth/send-otp")
def send_otp(payload: schemas.SendOTPSchema, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    otp_code = str(random.randint(100000, 999999))
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    otp_store[email] = {"code": otp_code, "expires_at": expires_at}
    
    send_otp_email(email, otp_code)
    return {"detail": "Verification code sent to your email"}

@router.post("/api/v1/auth/verify-otp")
def verify_otp(payload: schemas.VerifyOTPSchema):
    email = payload.email.strip().lower()
    stored = otp_store.get(email)
    if not stored or stored["code"] != payload.otp.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid verification code")
    if datetime.now(timezone.utc) > stored["expires_at"]:
        otp_store.pop(email, None)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification code has expired")
    
    return {"valid": True, "detail": "Email verified successfully"}

@router.post("/api/v1/auth/register", response_model=schemas.UserResponseSchema, status_code=status.HTTP_201_CREATED)
def register(user_data: schemas.UserRegisterSchema, db: Session = Depends(get_db)):
    email = user_data.email.strip().lower()
    db_user = crud.get_user_by_email(db, email=email)
    if db_user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")
    
    if user_data.otp is not None:
        stored = otp_store.get(email)
        if not stored or stored["code"] != user_data.otp.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid verification code")
        if datetime.now(timezone.utc) > stored["expires_at"]:
            otp_store.pop(email, None)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification code has expired")
        otp_store.pop(email, None)

    return crud.create_user(db=db, user_schema=user_data)

@router.post("/api/v1/auth/token", response_model=schemas.TokenResponseSchema)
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

@router.post("/api/v1/auth/refresh", response_model=schemas.TokenResponseSchema)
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

@router.post("/api/v1/auth/logout")
def logout(refresh_token: str, db: Session = Depends(get_db)):
    db_session = crud.get_session_by_token(db, refresh_token)
    if db_session:
        crud.delete_session(db, db_session)
    return {"detail": "Successfully logged out"}

from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
http_bearer = HTTPBearer(auto_error=False)

@router.get("/api/v1/auth/me", response_model=schemas.UserResponseSchema)
def get_me(credentials: HTTPAuthorizationCredentials = Depends(http_bearer), db: Session = Depends(get_db)):
    # Note: Gateway passes X-User-Id header, but this endpoint can also decode JWT directly when tested independently.
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authorization header")
        
    token = security.decode_token(credentials.credentials)
    if not token or not token.get("sub"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token details")
    
    user = crud.get_user(db, uuid.UUID(token["sub"]))
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user
