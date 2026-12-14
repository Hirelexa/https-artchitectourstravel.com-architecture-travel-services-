import os
from typing import Optional
from pydantic_settings import BaseSettings
from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv(usecwd=True))
env_parent = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.env"))
if os.path.exists(env_parent):
    load_dotenv(env_parent)


class Settings(BaseSettings):
    # Database — shares the same Postgres instance/database as the other
    # services, isolated in its own "brevo" schema. Read via BREVO_DB_* env
    # vars so this service never has to import another service's DB config.
    BREVO_DB_HOST: str = "localhost"
    BREVO_DB_PORT: str = "5432"
    BREVO_DB_NAME: str = "travel_os"
    BREVO_DB_USER: str = "postgres"
    BREVO_DB_PASSWORD: str = "Hirelexa2016"
    BREVO_DB_SSL: str = "false"

    # Auth — verifies JWTs issued by the admin portal's login flow using the
    # shared signing secret only (env var, not a code/DB dependency).
    SECRET_KEY: str = "your-super-secret-key-replace-this"
    ALGORITHM: str = "HS256"

    # Brevo (Sendinblue) API — no longer used to send email (client decision
    # 13/12/2026: every email goes by SMTP from info@artchitectours.com).
    BREVO_API_KEY: Optional[str] = None
    BREVO_FROM_EMAIL: str = "hello@artchitectours.com"
    BREVO_FROM_NAME: str = "Artchitectours"

    # Every email is sent by SMTP from info@artchitectours.com (client decision
    # 13/12/2026, integrations/identity.py) — never through Brevo.
    EMAIL_FROM: Optional[str] = None  # None = info@artchitectours.com
    EMAIL_FROM_NAME: Optional[str] = None  # None = Artchitectours
    EMAIL_REPLY_TO: Optional[str] = None  # None = info@artchitectours.com; "" = no Reply-To

    # SMTP — the one send path (the info@artchitectours.com mailbox's server)
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_SECURE: bool = False
    SMTP_USER: Optional[str] = None
    SMTP_PASS: Optional[str] = None
    SMTP_FROM: Optional[str] = None

    # SMS (Twilio) — optional; falls back to a mock/logged send when unset
    TWILIO_ACCOUNT_SID: Optional[str] = None
    TWILIO_AUTH_TOKEN: Optional[str] = None
    TWILIO_PHONE_NUMBER: Optional[str] = None

    # App
    APP_URL: str = "http://localhost:8000"
    FRONTEND_URL: str = "http://localhost:5175"

    # Uploads (campaign/template attachments)
    UPLOAD_DIR: str = "uploads_brevo"
    MAX_UPLOAD_SIZE_MB: int = 20

    # Rate limiting for public, unauthenticated endpoints (form submit, etc.)
    PUBLIC_ENDPOINT_RATE_LIMIT_MAX: int = 5
    PUBLIC_ENDPOINT_RATE_LIMIT_WINDOW_SECONDS: int = 3600

    # Cloudinary
    CLOUDINARY_CLOUD_NAME: Optional[str] = None
    CLOUDINARY_API_KEY: Optional[str] = None
    CLOUDINARY_API_SECRET: Optional[str] = None

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
