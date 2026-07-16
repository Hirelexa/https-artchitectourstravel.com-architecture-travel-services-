from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from ...db_config import get_db
from ... import schemas
from ...services import AuthService, PasswordResetService
from ...crud import SessionCRUD
from ...middleware.auth import get_current_user
from ...models import User

router = APIRouter()


@router.post("/register", response_model=schemas.UserResponse, status_code=status.HTTP_201_CREATED)
def register(data: schemas.UserRegister, db: Session = Depends(get_db)):
    return AuthService.register(db, data)


@router.post("/login", response_model=schemas.TokenResponse)
def login(data: schemas.UserLogin, db: Session = Depends(get_db)):
    return AuthService.login(db, data)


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
