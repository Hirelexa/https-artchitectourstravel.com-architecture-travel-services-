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

    # Stripe (unused — PayPal is the active payment integration; kept only so the
    # existing Stripe-backed MOT/admin code paths don't crash while still wired in)
    STRIPE_PUBLISHABLE_KEY: Optional[str] = None
    STRIPE_SECRET_KEY: Optional[str] = None
    STRIPE_WEBHOOK_SECRET: Optional[str] = None

    # PayPal
    PAYPAL_CLIENT_ID: Optional[str] = None
    PAYPAL_CLIENT_SECRET: Optional[str] = None
    PAYPAL_MODE: str = "sandbox"
    PAYPAL_WEBHOOK_ID: Optional[str] = None

    # Global Payments GP API — Open Banking ("pay by bank") for MOT Bank Transfer.
    # App ID/Key come from developer.globalpayments.com → My Account → Sandbox credentials.
    BANK_PAY_APP_ID: Optional[str] = None
    BANK_PAY_APP_KEY: Optional[str] = None
    BANK_PAY_MODE: str = "sandbox"                     # sandbox / live
    BANK_PAY_BASE_URL: Optional[str] = None            # override; default derived from BANK_PAY_MODE
    BANK_PAY_ACCOUNT_NAME: str = "transaction_processing"
    # Merchant country sent with the transaction, and the countries whose banks
    # the customer can pick (comma list; blank = GP default). GP's sandbox only
    # has UK mock banks: EUR sessions error in Token.io unless GB + "GB,IE".
    BANK_PAY_COUNTRY: str = "ES"
    BANK_PAY_BANK_COUNTRIES: str = ""
    # Beneficiary account the customer's bank pays into (SEPA needs IBAN + name).
    BANK_PAY_PAYEE_IBAN: Optional[str] = None
    BANK_PAY_PAYEE_NAME: Optional[str] = None
    BANK_PAY_PAYEE_ACCOUNT_NUMBER: Optional[str] = None  # GBP / Faster Payments only
    BANK_PAY_PAYEE_SORT_CODE: Optional[str] = None       # GBP / Faster Payments only
    # Publicly reachable base URL of this API, used for GP's status_url webhook
    # (e.g. an ngrok/cloudflared URL in dev). Unset → no webhook; the return page
    # still confirms the payment by querying GP server-side.
    BANK_PAY_WEBHOOK_BASE_URL: Optional[str] = None
    # DEV ONLY. GP only returns customers to https URLs, so a http://localhost
    # site can't be returned to directly. Point this at the public https URL of
    # backend/we_travel_service/scripts/bank_return_bridge.py (e.g. a cloudflared quick tunnel) and GP's
    # "Return to merchant" goes bank → bridge → http://localhost trip page.
    # Normally left blank: `bank_return_bridge.py --tunnel` writes its current
    # URL to <repo>/.bank_return_bridge_url and the backend reads it per request
    # (and health-checks it), so a new tunnel URL needs no .env edit / restart.
    BANK_PAY_DEV_RETURN_BRIDGE_URL: Optional[str] = None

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

    # Google Reviews (utils/google_reviews.py) — live Google reviews are merged
    # with the reviews entered in Admin → Content → Reviews, newest first.
    # a) Places API: both values set → up to 5 reviews per request (Google's
    #    cap); the legacy API is asked for the newest AND the most relevant 5,
    #    so up to 10 distinct reviews, plus the real rating / total count.
    GOOGLE_PLACES_API_KEY: str = ""
    GOOGLE_PLACE_ID: str = ""
    # b) Google Business Profile API — the only Google API that returns ALL the
    #    reviews (paginated). Used instead of Places when account, location and
    #    refresh token are set. Needs Business Profile API access approved for
    #    the Cloud project and a refresh token granted by an owner/manager of the
    #    profile (scope https://www.googleapis.com/auth/business.manage). The
    #    OAuth client defaults to the CRM Gmail client (GOOGLE_CLIENT_ID /
    #    GOOGLE_CLIENT_SECRET) when these two are blank.
    GOOGLE_BUSINESS_ACCOUNT_ID: str = ""      # "123…" or "accounts/123…"
    GOOGLE_BUSINESS_LOCATION_ID: str = ""     # "456…" or "locations/456…"
    GOOGLE_BUSINESS_REFRESH_TOKEN: str = ""
    GOOGLE_BUSINESS_CLIENT_ID: str = ""
    GOOGLE_BUSINESS_CLIENT_SECRET: str = ""
    # Reviews older than this many years are hidden from the website — only
    # when at least 3 newer ones remain. 0 = off (default: today the site's
    # only reviews are from 2020 and must not disappear).
    REVIEWS_MAX_AGE_YEARS: int = 0

    # Uploads
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE_MB: int = 100
    # Images are downscaled to 2400 px anyway; anything bigger is a camera RAW/
    # TIFF export the admin should resize first. Shown in the admin UI.
    MAX_IMAGE_UPLOAD_MB: int = 20
    # Public origin of the API for upload URLs stored in the database, e.g.
    # "https://api.artchitectours.com". When unset the URL is built from the
    # request (X-Forwarded-Proto / X-Forwarded-Host / Host).
    PUBLIC_BASE_URL: Optional[str] = None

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


_DEV_ENVS = {"development", "dev", "local", "test", "testing"}


def warn_if_localhost_urls(logger=None) -> list:
    """Startup check (audit 30/11 B8): TRIPS_SITE_URL / APP_URL default to
    localhost, so when production doesn't set them the task emails and file
    links point at localhost. Logs a WARNING per setting unless APP_ENV is
    explicitly a dev/test value (APP_ENV's own default can't tell). Returns
    the names it warned about."""
    import logging

    app_env = (os.getenv("APP_ENV") or "").strip().lower()
    if app_env in _DEV_ENVS:
        return []
    log = logger or logging.getLogger("uvicorn.error")
    warned = []
    for name in ("TRIPS_SITE_URL", "APP_URL"):
        value = str(getattr(settings, name, "") or "")
        if "localhost" in value or "127.0.0.1" in value:
            warned.append(name)
            log.warning(
                "[Config] %s is %s (localhost default) but APP_ENV is %r: links in emails "
                "will point at localhost. Set %s in the production .env "
                "(or APP_ENV=development for a local run).",
                name, value, app_env or "unset", name,
            )
    return warned
