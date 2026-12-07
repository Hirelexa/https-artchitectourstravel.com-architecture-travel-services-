import logging
import threading
import time
import uuid
from typing import Optional

import httpx

from ..config import settings

logger = logging.getLogger(__name__)


class PayPalInstrumentDeclinedError(Exception):
    """PayPal declined the buyer's chosen funding source (card/balance/bank)
    for this specific attempt — not a config/integration bug. PayPal's own
    guidance is to send the buyer back into checkout to pick another funding
    source rather than treat it as a hard failure."""


def _order_summary(data: dict) -> dict:
    """Order id, status and — when captured — the capture id, amount and
    currency (07/12: callers check that the captured amount is the amount due)."""
    capture_id = amount = currency = None
    try:
        capture = data["purchase_units"][0]["payments"]["captures"][0]
        capture_id = capture.get("id")
        amount = float(capture["amount"]["value"])
        currency = str(capture["amount"]["currency_code"]).upper()
    except (KeyError, IndexError, TypeError, ValueError):
        pass
    return {"order_id": data["id"], "status": data["status"], "capture_id": capture_id,
            "amount": amount, "currency": currency}


class PayPalUnavailableError(Exception):
    """PayPal could not be reached / kept failing after retries (timeouts, network
    errors, 5xx, rate limiting). Distinct from a request PayPal actively rejected."""


class PayPalClient:
    BASE_URL_SANDBOX = "https://api-m.sandbox.paypal.com"
    BASE_URL_LIVE = "https://api-m.paypal.com"

    # PayPal's sandbox regularly takes 2-4s per call, so httpx's 5s default is too tight.
    _TIMEOUT = httpx.Timeout(30.0, connect=10.0)
    _MAX_ATTEMPTS = 3
    _RETRY_STATUSES = {429, 500, 502, 503, 504}

    _client: httpx.Client | None = None
    _client_lock = threading.Lock()
    _token: str | None = None
    _token_expires_at: float = 0.0
    _token_lock = threading.Lock()

    # PAYPAL_MODE, PAYPAL_CLIENT_ID and PAYPAL_CLIENT_SECRET come from the server's
    # .env and are only read at container start — redeploy after changing them.
    @classmethod
    def _base_url(cls) -> str:
        return cls.BASE_URL_SANDBOX if settings.PAYPAL_MODE == "sandbox" else cls.BASE_URL_LIVE

    @classmethod
    def _http(cls) -> httpx.Client:
        # One shared client: keeps the TLS connection to PayPal alive between calls
        # instead of paying a fresh handshake for every request.
        if cls._client is None:
            with cls._client_lock:
                if cls._client is None:
                    cls._client = httpx.Client(timeout=cls._TIMEOUT)
        return cls._client

    @classmethod
    def _get_access_token(cls, force_refresh: bool = False) -> str:
        # Access tokens live ~9h; reuse one until shortly before it expires rather
        # than making an extra OAuth round trip for every payment call.
        with cls._token_lock:
            if not force_refresh and cls._token and time.time() < cls._token_expires_at:
                return cls._token
            resp = cls._http().post(
                f"{cls._base_url()}/v1/oauth2/token",
                data={"grant_type": "client_credentials"},
                auth=(settings.PAYPAL_CLIENT_ID, settings.PAYPAL_CLIENT_SECRET),
            )
            resp.raise_for_status()
            body = resp.json()
            cls._token = body["access_token"]
            cls._token_expires_at = time.time() + max(60, int(body.get("expires_in", 300)) - 120)
            return cls._token

    @classmethod
    def _request(cls, method: str, path: str, *, request_id: str | None = None, **kwargs) -> httpx.Response:
        """Authenticated PayPal API call with retries on transient failures.

        `request_id` is sent as PayPal-Request-Id so retries of the same call are
        idempotent on PayPal's side (a retry can never create a second order or
        capture/refund twice). A new logical call must pass a new id.
        """
        url = f"{cls._base_url()}{path}"
        headers = {"Content-Type": "application/json"}
        if request_id:
            headers["PayPal-Request-Id"] = request_id
        last_error: Exception | None = None
        refreshed_token = False
        for attempt in range(1, cls._MAX_ATTEMPTS + 1):
            try:
                headers["Authorization"] = f"Bearer {cls._get_access_token()}"
                resp = cls._http().request(method, url, headers=headers, **kwargs)
                if resp.status_code == 401 and not refreshed_token:
                    # Cached token was revoked/expired early — get a fresh one and retry.
                    refreshed_token = True
                    cls._get_access_token(force_refresh=True)
                    continue
                if resp.status_code in cls._RETRY_STATUSES and attempt < cls._MAX_ATTEMPTS:
                    logger.warning("PayPal %s %s -> HTTP %s (attempt %d/%d), retrying", method, path, resp.status_code, attempt, cls._MAX_ATTEMPTS)
                    time.sleep(0.5 * attempt)
                    continue
                return resp
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                logger.warning("PayPal %s %s failed (attempt %d/%d): %s: %s", method, path, attempt, cls._MAX_ATTEMPTS, type(exc).__name__, exc)
                if attempt < cls._MAX_ATTEMPTS:
                    time.sleep(0.5 * attempt)
        logger.error("PayPal %s %s unavailable after %d attempts: %s", method, path, cls._MAX_ATTEMPTS, last_error)
        raise PayPalUnavailableError(f"PayPal did not respond ({type(last_error).__name__})") from last_error

    @classmethod
    def create_order(cls, amount: float, currency: str = "USD", custom_id: Optional[str] = None) -> dict:
        unit = {"amount": {"currency_code": currency, "value": f"{amount:.2f}"}}
        if custom_id:
            unit["custom_id"] = str(custom_id)
        resp = cls._request(
            "POST", "/v2/checkout/orders",
            request_id=uuid.uuid4().hex,
            json={
                "intent": "CAPTURE",
                "purchase_units": [unit],
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return {"order_id": data["id"], "status": data["status"]}

    @classmethod
    def capture_order(cls, order_id: str) -> dict:
        # Keyed by order_id (not a fresh uuid per call) so a genuine duplicate
        # capture attempt for the same order — a double-clicked button, the
        # PayPal SDK re-firing onApprove, or our own frontend retrying after a
        # slow/timed-out response — is recognized by PayPal as a retry of the
        # same logical call instead of a second, conflicting one.
        resp = cls._request("POST", f"/v2/checkout/orders/{order_id}/capture", request_id=f"capture-{order_id}")
        if resp.status_code == 422:
            try:
                issues = {d.get("issue") for d in resp.json().get("details", [])}
            except Exception:
                issues = set()
            if "INSTRUMENT_DECLINED" in issues:
                raise PayPalInstrumentDeclinedError()
            if "ORDER_ALREADY_CAPTURED" in issues:
                # PayPal's idempotency window already passed, or the retry hit a
                # different app instance — either way the order was genuinely
                # captured already. Look up its existing capture instead of
                # surfacing this as a payment failure to a customer who already paid.
                return cls._get_order(order_id)
        if not resp.is_success:
            # Logged here (not just re-raised) because raise_for_status()'s
            # HTTPStatusError only carries the status line — the caller's
            # generic except block would otherwise lose PayPal's actual issue
            # code (e.g. why a non-instrument-declined capture failed).
            logger.error("PayPal capture failed for order %s: HTTP %s %s", order_id, resp.status_code, resp.text[:1000])
        resp.raise_for_status()
        return _order_summary(resp.json())

    @classmethod
    def _get_order(cls, order_id: str) -> dict:
        resp = cls._request("GET", f"/v2/checkout/orders/{order_id}")
        resp.raise_for_status()
        return _order_summary(resp.json())

    @classmethod
    def refund_capture(cls, capture_id: str, amount: float | None = None, currency: str = "USD") -> dict:
        body = {}
        if amount is not None:
            body = {"amount": {"value": f"{amount:.2f}", "currency_code": currency}}
        resp = cls._request("POST", f"/v2/payments/captures/{capture_id}/refund", request_id=uuid.uuid4().hex, json=body)
        resp.raise_for_status()
        data = resp.json()
        return {"refund_id": data["id"], "status": data["status"]}

    @classmethod
    def verify_webhook_signature(cls, headers: dict, body: bytes, webhook_id: str) -> bool:
        import json
        payload = {
            "auth_algo": headers.get("paypal-auth-algo"),
            "cert_url": headers.get("paypal-cert-url"),
            "transmission_id": headers.get("paypal-transmission-id"),
            "transmission_sig": headers.get("paypal-transmission-sig"),
            "transmission_time": headers.get("paypal-transmission-time"),
            "webhook_id": webhook_id,
            "webhook_event": json.loads(body),
        }
        resp = cls._request("POST", "/v1/notifications/verify-webhook-signature", json=payload)
        resp.raise_for_status()
        return resp.json().get("verification_status") == "SUCCESS"
