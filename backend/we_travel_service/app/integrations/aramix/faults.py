"""Response inspection + typed exceptions for the Aramix SOAP service.

Every Aramix response object exposes `Error` (None == OK). Booking responses also
expose `Warnings[]`. `W001_DIFFEMB` is a *warning*, never an error — the caller
handles it as a price-change handshake."""
import logging

from .constants import WARN_PRICE_DIFF

logger = logging.getLogger(__name__)


class AramixError(Exception):
    """A provider-level error (`response.Error` was set) or a client-side guard."""

    def __init__(self, code: str | None, message: str | None):
        self.code = code or "UNKNOWN"
        self.message = message or "Aramix returned an error"
        super().__init__(f"[{self.code}] {self.message}")


class AramixUnavailable(AramixError):
    """Transport failure / not configured / library missing — distinct from a
    provider error so callers can degrade gracefully (e.g. MOT search fallback)."""

    def __init__(self, message: str):
        super().__init__("ARAMIX_UNAVAILABLE", message)


class AramixWarning:
    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message


def _attr(obj, *names):
    for n in names:
        v = getattr(obj, n, None)
        if v is not None:
            return v
    return None


def raise_for_error(response) -> None:
    """Call first on every response. Raises AramixError when `.Error` is set."""
    err = getattr(response, "Error", None)
    if not err:
        return
    code = _attr(err, "Code", "ErrorCode", "Codigo")
    message = _attr(err, "Message", "Description", "Descripcion") or str(err)
    logger.warning("Aramix error code=%s message=%s", code, message)
    raise AramixError(code, message)


def collect_warnings(response) -> list[AramixWarning]:
    raw = list(getattr(response, "Warnings", None) or [])
    booking = getattr(response, "AirBooking", None)
    if booking is not None:
        raw += list(getattr(booking, "Warnings", None) or [])
    out = []
    for w in raw:
        code = _attr(w, "WarningCode", "Code", "Codigo") or str(w)
        out.append(AramixWarning(code, _attr(w, "Description", "Message", "Descripcion")))
    return out


def price_diff_warning(warnings: list[AramixWarning]) -> bool:
    return any(w.code == WARN_PRICE_DIFF for w in warnings)
