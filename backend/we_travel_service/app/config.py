from pydantic_settings import BaseSettings
from typing import Optional
from dotenv import load_dotenv
import os

config_dir = os.path.dirname(os.path.abspath(__file__))
env_path = os.path.join(config_dir, "..", "..", "..", ".env")
# override=True so editing .env (e.g. adding ARAMIX_* credentials) and hot-reloading
# actually takes effect — without it, values locked into os.environ by an earlier
# load_dotenv (main.py) on first boot would stick until a full process restart.
load_dotenv(env_path, override=True)


class Settings(BaseSettings):
    # Database
    DB_HOST: str = "localhost"
    DB_PORT: str = "5432"
    DB_NAME: str = "artchitectours"
    DB_USER: str = "postgres"
    DB_PASSWORD: str = "hirelexa"
    DB_SSL: str = "false"

    # Auth
    SECRET_KEY: str = "your-super-secret-key-replace-this"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Stripe
    STRIPE_PUBLISHABLE_KEY: Optional[str] = "pk_test_51PrEHfP2HFbEuYg0jBzH6EVrrt23f6XnqNxIuDlE2GgGRowegTbveyqReAvWLiPKCJn0XgQ14EXOpiUSLZBQcrSK00tpfU4UWU"
    STRIPE_SECRET_KEY: Optional[str] = "sk_test_51PrEHfP2HFbEuYg0ccIu1DjEAJ8A9mcMKoye7nILwyRpqI5xMQY1ecIyVErKVDedHCihZJ4sGORBMICThTfwjKxr008WVio2qs"
    STRIPE_WEBHOOK_SECRET: Optional[str] = None

    # PayPal
    PAYPAL_CLIENT_ID: Optional[str] = None
    PAYPAL_CLIENT_SECRET: Optional[str] = None
    PAYPAL_MODE: str = "sandbox"

    # Brevo
    BREVO_API_KEY: Optional[str] = None
    BREVO_FROM_EMAIL: str = "hello@artchitectours.com"
    BREVO_FROM_NAME: str = "Artchitectours"

    # SMTP (used in preference to Brevo when configured)
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_SECURE: bool = False
    SMTP_USER: Optional[str] = None
    SMTP_PASS: Optional[str] = None
    SMTP_FROM: Optional[str] = None

    # OpenAI
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL: str = "gpt-4o"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # Cross-service webhook mesh (realtime sync between trip/tours/we_travel services)
    WEBHOOK_SHARED_SECRET: str = "dev-webhook-shared-secret-change-me"
    # trip-service runs standalone on its own port (docker-compose "trip-service"),
    # while tours_service/we_travel_service only run mounted inside the combined
    # root `main.py` app (port 8000) at /tours and /we-travel respectively.
    TRIP_SERVICE_URL: str = "http://localhost:8007"
    TOURS_SERVICE_URL: str = "http://localhost:8000/tours"
    WE_TRAVEL_SERVICE_URL: str = "http://localhost:8000/we-travel"

    # App
    APP_ENV: str = "development"
    APP_URL: str = "http://localhost:8000"
    FRONTEND_URL: str = "http://localhost:3000"
    # Public trips site (artchitectours-grid-journey) — used to link back to a trip
    # from the "new trip" newsletter email.
    TRIPS_SITE_URL: str = "http://localhost:8080"

    # Google Reviews (Places API) — when both are set, the public reviews
    # endpoint automatically shows live Google reviews instead of the
    # manually-entered SiteReview fallback list.
    GOOGLE_PLACES_API_KEY: str = ""
    GOOGLE_PLACE_ID: str = ""

    # Uploads
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE_MB: int = 100

    # ─── Aramix / Servivuelo flight engine (SOAP/WCF) ───
    # Start on TEST. Production is an env-only switch (URLs + credentials).
    ARAMIX_ENABLED: bool = True
    ARAMIX_ENV: str = "test"
    ARAMIX_WSDL_URL: str = "http://integrawspublico.aramix.es/v1_0/ServiceAereo.svc?singleWsdl"
    ARAMIX_SERVICE_URL: str = "http://integrawspublico.aramix.es/v1_0/ServiceAereo.svc"
    ARAMIX_AGENCY_ID: Optional[str] = None
    ARAMIX_USER_ID: Optional[str] = None
    ARAMIX_PASSWORD: Optional[str] = None
    ARAMIX_PAYMENT_FORM: str = "SAL"        # Saldo / prepaid balance (Amadeus + NDC auto-issue)
    ARAMIX_MAX_PRICE_DIFF: float = 0.0      # auto-accept W001_DIFFEMB delta up to this; else require explicit accept
    ARAMIX_TIMEOUT_SECONDS: int = 45
    ARAMIX_SOAP_LOG: bool = True

    # ─── Booking.com hotel search (RapidAPI) — MOT wizard "hotels per city" ───
    BOOKING_COM_API_KEY: Optional[str] = None
    RAPIDAPI_BOOKING_HOST: str = "booking-com15.p.rapidapi.com"

    # ─── Cloudinary — persistent off-box storage for CMS image/video uploads ───
    # When all three are set, uploads go to Cloudinary and the DB stores a
    # cloudinary URL that survives container redeploys. Unset → local-disk
    # fallback (fine for dev, wiped on every deploy in prod).
    CLOUDINARY_CLOUD_NAME: Optional[str] = None
    CLOUDINARY_API_KEY: Optional[str] = None
    CLOUDINARY_API_SECRET: Optional[str] = None
    CLOUDINARY_FOLDER: str = "artchitectours/cms"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
