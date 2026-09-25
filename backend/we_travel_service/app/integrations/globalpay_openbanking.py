"""Global Payments GP API — Open Banking ("pay by bank") for the MOT checkout.

Flow: create_bank_payment() starts a SALE with payment_method.apm.provider =
OPEN_BANKING and returns GP's redirect_url (the customer picks their bank and
authorises there). GP then POSTs the transaction to our status_url, and the
customer comes back to return_url. Neither of those is trusted on its own — the
booking is only marked paid after get_transaction() confirms it server-side.

Only EUR (SEPA) and GBP (Faster Payments) are supported by GP Open Banking;
USD is rejected by the gateway (verified against the sandbox).

Credentials come from the repo-root .env: BANK_PAY_APP_ID / BANK_PAY_APP_KEY.
"""
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
import uuid

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

SUPPORTED_CURRENCIES = {"EUR", "GBP"}

# GP transaction.status values that mean the money moved / definitely didn't.
_PAID_STATUSES = {"CAPTURED", "FUNDED"}
_FAILED_STATUSES = {"DECLINED", "FAILED", "REJECTED", "REVERSED", "CANCELLED"}
# payment_method.message values (see GP SDK BankPaymentStatus) that are terminal failures.
_FAILED_MESSAGES = {"PAYMENT_NOT_COMPLETED", "INVALID_STATUS"}


class BankPaymentUnavailableError(Exception):
    """GP could not be reached / kept failing after retries."""


class BankPaymentRejectedError(Exception):
    """GP actively rejected the request (bad data, unsupported currency...)."""


def normalize_status(txn: dict) -> str:
    """Maps a GP transaction to paid | failed | pending."""
    status = (txn.get("status") or "").upper()
    message = ((txn.get("payment_method") or {}).get("message") or "").upper()
    if status in _PAID_STATUSES or message == "SUCCESS":
        return "paid"
    if status in _FAILED_STATUSES or message in _FAILED_MESSAGES or message.startswith("FAILURE_"):
        return "failed"
    return "pending"


def remittance_text(value: str) -> str:
    """GP only accepts letters, digits and spaces in the remittance reference
    (a hyphen returns 40090 INVALID_REQUEST_DATA), and rejects very short values
    (1 char fails, 5 passes — verified in sandbox). Max 18 chars for SEPA."""
    text = re.sub(r"[^A-Za-z0-9 ]+", " ", value or "").strip()[:18].strip()
    return text if len(text) >= 5 else "ARTCHITECTOURS"


def gp_https_url(url: str) -> str:
    """GP rejects non-https notification URLs (http://localhost fails, while
    https://localhost passes). Upgrade local dev URLs so the request is accepted;
    in dev the browser return then won't load and the webhook can't reach us, so
    the wizard confirms by polling bank-status (or use a https tunnel)."""
    for host in ("http://localhost", "http://127.0.0.1"):
        if url.startswith(host):
            return "https://" + url[len("http://"):]
    return url


class GlobalPayOpenBankingClient:
    BASE_URL_SANDBOX = "https://apis.sandbox.globalpay.com/ucp"
    BASE_URL_LIVE = "https://apis.globalpay.com/ucp"
    API_VERSION = "2021-03-22"

    _TIMEOUT = httpx.Timeout(30.0, connect=10.0)
    _MAX_ATTEMPTS = 3
    _RETRY_STATUSES = {429, 500, 503, 504}

    _client: httpx.Client | None = None
    _client_lock = threading.Lock()
    _token: str | None = None
    _token_expires_at: float = 0.0
    _token_lock = threading.Lock()

    @classmethod
    def is_configured(cls) -> bool:
        return bool(settings.BANK_PAY_APP_ID and settings.BANK_PAY_APP_KEY
                    and settings.BANK_PAY_PAYEE_IBAN and settings.BANK_PAY_PAYEE_NAME)

    @classmethod
    def _base_url(cls) -> str:
        if settings.BANK_PAY_BASE_URL:
            return settings.BANK_PAY_BASE_URL.rstrip("/")
        return cls.BASE_URL_SANDBOX if settings.BANK_PAY_MODE == "sandbox" else cls.BASE_URL_LIVE

    @classmethod
    def _http(cls) -> httpx.Client:
        if cls._client is None:
            with cls._client_lock:
                if cls._client is None:
                    cls._client = httpx.Client(timeout=cls._TIMEOUT)
        return cls._client

    @classmethod
    def _get_access_token(cls, force_refresh: bool = False) -> str:
        # GP tokens are valid for 24h by default; reuse until shortly before expiry.
        with cls._token_lock:
            if not force_refresh and cls._token and time.time() < cls._token_expires_at:
                return cls._token
            nonce = secrets.token_hex(16)
            resp = cls._http().post(
                f"{cls._base_url()}/accesstoken",
                headers={"X-GP-Version": cls.API_VERSION, "Content-Type": "application/json"},
                json={
                    "app_id": settings.BANK_PAY_APP_ID,
                    "nonce": nonce,
                    # GP's documented secret: SHA-512 of nonce + app key.
                    "secret": hashlib.sha512((nonce + settings.BANK_PAY_APP_KEY).encode()).hexdigest(),
                    "grant_type": "client_credentials",
                },
            )
            if not resp.is_success:
                logger.error("GP access token failed: HTTP %s %s", resp.status_code, resp.text[:500])
            resp.raise_for_status()
            body = resp.json()
            cls._token = body["token"]
            ttl = int(body.get("seconds_to_expire") or 3600)
            cls._token_expires_at = time.time() + max(60, ttl - 300)
            return cls._token

    @classmethod
    def _request(cls, method: str, path: str, **kwargs) -> httpx.Response:
        url = f"{cls._base_url()}{path}"
        headers = {"X-GP-Version": cls.API_VERSION, "Content-Type": "application/json"}
        last_error: Exception | None = None
        refreshed_token = False
        for attempt in range(1, cls._MAX_ATTEMPTS + 1):
            try:
                headers["Authorization"] = f"Bearer {cls._get_access_token()}"
                resp = cls._http().request(method, url, headers=headers, **kwargs)
                if resp.status_code == 401 and not refreshed_token:
                    refreshed_token = True
                    cls._get_access_token(force_refresh=True)
                    continue
                # POST /transactions is not retried on 5xx: GP has no idempotency
                # key, so a retry after a timeout could start a second payment.
                if method == "GET" and resp.status_code in cls._RETRY_STATUSES and attempt < cls._MAX_ATTEMPTS:
                    time.sleep(0.5 * attempt)
                    continue
                return resp
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                logger.warning("GP %s %s failed (attempt %d/%d): %s", method, path, attempt, cls._MAX_ATTEMPTS, exc)
                if method != "GET":
                    break
                if attempt < cls._MAX_ATTEMPTS:
                    time.sleep(0.5 * attempt)
        raise BankPaymentUnavailableError(f"Global Payments did not respond ({type(last_error).__name__})") from last_error

    @classmethod
    def create_bank_payment(cls, *, amount: float, currency: str, reference: str,
                            remittance: str, payer_name: str, return_url: str,
                            status_url: str) -> dict:
        """Starts an Open Banking SALE. Returns {transaction_id, redirect_url, status}."""
        currency = (currency or "EUR").upper()
        if currency not in SUPPORTED_CURRENCIES:
            raise BankPaymentRejectedError(f"Bank payment is not available in {currency}.")
        bank_transfer = {
            "iban": settings.BANK_PAY_PAYEE_IBAN if currency == "EUR" else "",
            "account_number": (settings.BANK_PAY_PAYEE_ACCOUNT_NUMBER or "") if currency == "GBP" else "",
            "bank": {"name": settings.BANK_PAY_PAYEE_NAME},
            "remittance_reference": {"type": "TEXT", "value": remittance_text(remittance)},
        }
        if currency == "GBP":
            bank_transfer["bank"]["code"] = settings.BANK_PAY_PAYEE_SORT_CODE or ""
        body = {
            "account_name": settings.BANK_PAY_ACCOUNT_NAME,
            "channel": "CNP",
            "country": settings.BANK_PAY_COUNTRY or "ES",
            "type": "SALE",
            "capture_mode": "AUTO",
            # GP amounts are in minor units, as strings.
            "amount": str(int(round(amount * 100))),
            "currency": currency,
            "reference": reference or str(uuid.uuid4()),
            "payment_method": {
                "name": (payer_name or "")[:100],
                "entry_mode": "ECOM",
                "apm": {"provider": "OPEN_BANKING", "countries": [
                    c.strip().upper() for c in (settings.BANK_PAY_BANK_COUNTRIES or "").split(",") if c.strip()
                ]},
                "bank_transfer": bank_transfer,
            },
            "notifications": {"return_url": gp_https_url(return_url), "status_url": gp_https_url(status_url)},
        }
        resp = cls._request("POST", "/transactions", json=body)
        if not resp.is_success:
            logger.error("GP bank payment create failed: HTTP %s %s", resp.status_code, resp.text[:1000])
            if 400 <= resp.status_code < 500:
                raise BankPaymentRejectedError(resp.json().get("detailed_error_description") or "Request rejected")
            raise BankPaymentUnavailableError(f"HTTP {resp.status_code}")
        data = resp.json()
        redirect_url = (data.get("payment_method") or {}).get("redirect_url")
        if not data.get("id") or not redirect_url:
            raise BankPaymentUnavailableError("Global Payments returned no redirect URL")
        return {"transaction_id": data["id"], "redirect_url": redirect_url, "status": data.get("status")}

    @classmethod
    def get_transaction(cls, transaction_id: str) -> dict:
        resp = cls._request("GET", f"/transactions/{transaction_id}")
        if not resp.is_success:
            logger.error("GP get transaction %s failed: HTTP %s %s", transaction_id, resp.status_code, resp.text[:500])
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def verify_signature(raw_body: bytes, signature: str | None) -> bool:
        """X-GP-Signature = sha512(minified JSON body + app key). GP minifies with
        unescaped slashes/unicode (PHP JSON_UNESCAPED_SLASHES|UNICODE), so we
        check both the raw body and the re-minified form."""
        if not signature or not settings.BANK_PAY_APP_KEY:
            return False
        key = settings.BANK_PAY_APP_KEY
        candidates = [raw_body.decode("utf-8", errors="replace").strip()]
        try:
            candidates.append(json.dumps(json.loads(raw_body), separators=(",", ":"), ensure_ascii=False))
        except ValueError:
            pass
        sig = signature.strip().lower()
        return any(hmac.compare_digest(hashlib.sha512((c + key).encode()).hexdigest(), sig) for c in candidates)
