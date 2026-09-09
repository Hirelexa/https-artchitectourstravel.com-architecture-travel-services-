# Aramix Flight API — Implementation Guide ("how to implement")

**Companion to:** `ARAMIX_FLIGHT_INTEGRATION_PLAN.md` (the plan). This file is the *code-level* how‑to.
**Source of truth:** `wcfMotorPublicoAramix_Integracion.pdf`. No undocumented fields or behaviour.
**Target service:** `backend/we_travel_service` (mounted at `/we-travel`).
**Nothing existing is rewritten** — this is additive: one new integration package, 8 new tables, new schemas module, new CRUD/service modules, one new router, and a small wiring change in the already‑present **Make Your Own Trip (MOT)** flight step.

> Current repo already contains a *stubbed* `app/integrations/servivuelo_client.py` (Servivuelo = Aramix's public engine) returning hard‑coded flights, wired into `app/routers/mot.py` → `POST /api/v1/mot/public/flights/search`. Step 9 below replaces that stub with the real Aramix `AirAvailSearch` **without changing the MOT request/response contract the frontend already uses.**

---

## 0. Conventions this guide follows (from the existing code)

| Concern | Existing pattern | Where |
|---|---|---|
| Settings | `class Settings(BaseSettings)` with typed attrs; `.env` loaded from repo root via `load_dotenv` | `app/config.py` |
| Integration module | plain module, `logger = logging.getLogger(__name__)`, creds via `os.getenv(...)`, returns plain dicts, lazy 3rd‑party import | `app/integrations/servivuelo_client.py`, `stripe.py` |
| Models | `str, enum.Enum` enums; `Column(String, primary_key=True, default=generate_uuid)`; `Enum(SomeEnum)` cols; banner comment block | `app/models.py` (MOT block at bottom) |
| Schemas | Pydantic v2, package `app/schemas/` re‑exporting submodules via `from .x import *` | `app/schemas/__init__.py`, `mot_schemas.py` |
| CRUD | `class XxxCRUD:` with `@staticmethod` methods, pure persistence | `app/crud.py` |
| Service | `class XxxService:` `@staticmethod`, orchestration + realtime | `app/services.py` |
| Router | self‑contained `APIRouter(prefix="/api/v1/<x>", tags=[...])`, registered in `app/app.py` with `from .routers import <mod>` | `app/routers/mot.py` |
| New tables | picked up automatically by `Base.metadata.create_all(bind=engine)` in `app/app.py` lifespan; add idempotent `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` only for columns added to *existing* tables | `app/app.py` |
| Realtime | `enqueue_and_broadcast(db, event_type, data)` right after `db.commit()` | `app/realtime/publisher.py` |

---

## 1. Dependencies

`requirements.txt` — add the SOAP stack (nothing else in the repo pulls it):

```diff
+zeep==4.2.1          # SOAP/WSDL client (pulls lxml); `requests` is already a dependency
```

Install:

```bash
pip install zeep==4.2.1
```

`zeep` parses the WCF `?singleWsdl` document in one request and exposes every operation as `client.service.<OperationName>(...)`.

---

## 2. Configuration (env only — never reaches any frontend)

### 2a. `.env` (repo root) — real Test values

```ini
# ─── Aramix / Servivuelo flight engine ───
ARAMIX_ENV=test
ARAMIX_WSDL_URL=http://integrawspublico.aramix.es/v1_0/ServiceAereo.svc?singleWsdl
ARAMIX_SERVICE_URL=http://integrawspublico.aramix.es/v1_0/ServiceAereo.svc
ARAMIX_AGENCY_ID=__from_servivuelo__
ARAMIX_USER_ID=__from_servivuelo__
ARAMIX_PASSWORD=__from_servivuelo__
ARAMIX_PAYMENT_FORM=SAL
ARAMIX_MAX_PRICE_DIFF=0
ARAMIX_TIMEOUT_SECONDS=45
ARAMIX_SOAP_LOG=true
```

### 2b. `.env.example` — same keys, placeholder values (create the file if absent, or append).

### 2c. `app/config.py` — add inside `class Settings`

```python
    # ─── Aramix / Servivuelo flight engine ───
    ARAMIX_ENV: str = "test"
    ARAMIX_WSDL_URL: str = "http://integrawspublico.aramix.es/v1_0/ServiceAereo.svc?singleWsdl"
    ARAMIX_SERVICE_URL: str = "http://integrawspublico.aramix.es/v1_0/ServiceAereo.svc"
    ARAMIX_AGENCY_ID: Optional[str] = None
    ARAMIX_USER_ID: Optional[str] = None
    ARAMIX_PASSWORD: Optional[str] = None
    ARAMIX_PAYMENT_FORM: str = "SAL"        # Saldo / prepaid balance
    ARAMIX_MAX_PRICE_DIFF: float = 0.0      # auto-accept W001 delta up to this; else require explicit accept
    ARAMIX_TIMEOUT_SECONDS: int = 45
    ARAMIX_SOAP_LOG: bool = True
```

Credential attrs default to `None` (not a fake value) so a misconfigured deploy fails loudly the first time the client is built (§3).

---

## 3. SOAP client package — `app/integrations/aramix/`

```
app/integrations/aramix/
├── __init__.py        # get_client() + re-exports
├── constants.py       # enums / codes
├── credentials.py     # AuthenticationCredentials builder
├── faults.py          # AramixError / AramixWarning + response inspection
├── client.py          # AramixClient — one thin method per web method
└── mappers.py         # SOAP object <-> clean DTO  (ONLY place SOAP shapes are touched)
```

### 3a. `constants.py`

```python
import enum


class FlightProvider(str, enum.Enum):
    AMADEUS = "amadeus"
    NDC = "ndc"
    LOWCOST = "lowcost"


class FlightBookingState(str, enum.Enum):
    DRAFT = "DRAFT"
    CREATED = "CREATED"
    PRICE_CHANGED = "PRICE_CHANGED"          # W001_DIFFEMB seen, waiting for explicit accept
    MARKED_TO_TICKETING = "MARKED_TO_TICKETING"
    TICKETED = "TICKETED"
    PENDING = "PENDING"                      # LowCost LCP
    CANCELLED = "CANCELLED"
    TICKETS_CANCELLED = "TICKETS_CANCELLED"
    FAILED = "FAILED"


class TravelfusionStatus(str, enum.Enum):
    LCE = "LCE"   # Succeeded
    LCC = "LCC"   # Failed  -> restart whole flow
    LCP = "LCP"   # Pending -> DO NOT rebook, operators reconcile


class IncludeNDC(str, enum.Enum):
    NONE = "SinNDC"
    WITH = "ConNDC"
    ONLY = "SoloNDC"


# Documented codes (PDF §Errores/Warnings)
ERR_INVALID_CREDENTIALS = "E001_ERRCRED"
ERR_AGENCY_CARD_INVALID = "E002_TJNOVALD"
WARN_PRICE_DIFF = "W001_DIFFEMB"
```

### 3b. `credentials.py`

```python
import os
from ...config import settings


def build_credentials() -> dict:
    """AuthenticationCredentials — the mandatory first arg of every Aramix web method."""
    agency = settings.ARAMIX_AGENCY_ID or os.getenv("ARAMIX_AGENCY_ID")
    user = settings.ARAMIX_USER_ID or os.getenv("ARAMIX_USER_ID")
    password = settings.ARAMIX_PASSWORD or os.getenv("ARAMIX_PASSWORD")
    if not (agency and user and password):
        raise RuntimeError(
            "Aramix credentials missing: set ARAMIX_AGENCY_ID / ARAMIX_USER_ID / ARAMIX_PASSWORD in .env"
        )
    return {"AgencyID": agency, "UserID": user, "Password": password}
```

### 3c. `faults.py`

```python
import logging
from .constants import WARN_PRICE_DIFF

logger = logging.getLogger(__name__)


class AramixError(Exception):
    def __init__(self, code: str | None, message: str | None):
        self.code = code or "UNKNOWN"
        self.message = message or "Aramix returned an error"
        super().__init__(f"[{self.code}] {self.message}")


class AramixWarning:
    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message


def _get(obj, name):
    """zeep objects support attribute access; be tolerant of None."""
    return getattr(obj, name, None) if obj is not None else None


def raise_for_error(response) -> None:
    """Every response object exposes `Error` (None == OK). Call this first, always."""
    err = _get(response, "Error")
    if err is None:
        return
    code = _get(err, "Code") or _get(err, "ErrorCode")
    message = _get(err, "Message") or _get(err, "Description") or str(err)
    logger.warning("Aramix error code=%s message=%s", code, message)
    raise AramixError(code, message)


def collect_warnings(response) -> list[AramixWarning]:
    raw = _get(response, "Warnings") or []
    out = []
    for w in raw:
        code = _get(w, "Code") or _get(w, "WarningCode") or str(w)
        out.append(AramixWarning(code, _get(w, "Message")))
    return out


def price_diff_warning(warnings: list[AramixWarning]) -> bool:
    return any(w.code == WARN_PRICE_DIFF for w in warnings)
```

### 3d. `client.py`

```python
import logging
import threading

from ...config import settings
from .credentials import build_credentials
from .faults import raise_for_error

logger = logging.getLogger(__name__)

_client = None
_lock = threading.Lock()


def _build_zeep_client():
    from zeep import Client, Settings as ZeepSettings
    from zeep.transports import Transport
    from requests import Session

    session = Session()
    transport = Transport(session=session, timeout=settings.ARAMIX_TIMEOUT_SECONDS,
                          operation_timeout=settings.ARAMIX_TIMEOUT_SECONDS)
    zsettings = ZeepSettings(strict=False, xml_huge_tree=True)
    client = Client(settings.ARAMIX_WSDL_URL, transport=transport, settings=zsettings)
    # Pin the endpoint (WSDL may advertise a different host than we want per env)
    client.service._binding_options["address"] = settings.ARAMIX_SERVICE_URL
    return client


def get_zeep():
    global _client
    if _client is None:
        with _lock:
            if _client is None:
                logger.info("Building Aramix zeep client env=%s", settings.ARAMIX_ENV)
                _client = _build_zeep_client()
    return _client


class AramixClient:
    """One thin method per documented web method. Injects credentials, checks Error, logs envelopes.
    Returns the raw zeep response object — mapping to DTOs happens in mappers.py."""

    def _call(self, operation: str, payload: dict):
        svc = getattr(get_zeep().service, operation)
        args = {"credentials": build_credentials(), **payload}
        if settings.ARAMIX_SOAP_LOG:
            logger.info("Aramix -> %s payload_keys=%s", operation, list(payload.keys()))
        try:
            response = svc(**args)
        except Exception:                      # transport / socket -> one retry
            logger.warning("Aramix %s transport error, retrying once", operation)
            response = svc(**args)
        if settings.ARAMIX_SOAP_LOG:
            logger.debug("Aramix <- %s raw=%s", operation, response)
        raise_for_error(response)
        return response

    # ── search ────────────────────────────────────────────────
    def air_avail_search(self, rq: dict):                 return self._call("AirAvailSearch", {"request": rq})
    def air_avail_calendar_search(self, rq: dict):        return self._call("AirAvailCalendarSearch", {"request": rq})
    def air_avail_multi_segment_search(self, rq: dict):   return self._call("AirAvailMultiSegmentSearch", {"request": rq})
    def air_avail_get_rate_notes(self, rq: dict):         return self._call("AirAvailGetRateNotes", {"request": rq})
    def air_avail_get_fare_families(self, rq: dict):      return self._call("AirAvailGetFareFamilies", {"request": rq})
    def air_destination_airports_list(self, rq: dict | None = None):
        return self._call("AirDestinationAirportsList", {"request": rq or {}})
    def air_municipal_code_list(self, rq: dict | None = None):
        return self._call("AirMunicipalCodeList", {"request": rq or {}})

    # ── Amadeus booking lifecycle ─────────────────────────────
    def air_booking_create(self, rq: dict):              return self._call("AirBookingCreate", {"request": rq})
    def air_booking_edit(self, rq: dict):                return self._call("AirBookingEdit", {"request": rq})
    def air_booking_mark_to_ticketing(self, rq: dict):   return self._call("AirBookingMarkToTicketing", {"request": rq})
    def air_booking_ticketing(self, rq: dict):           return self._call("AirBookingTicketing", {"request": rq})
    def air_booking_cancel(self, rq: dict):              return self._call("AirBookingCancel", {"request": rq})
    def air_booking_cancel_tickets(self, rq: dict):      return self._call("AirBookingCancelTickets", {"request": rq})
    def air_booking_update_price(self, rq: dict):        return self._call("AirBookingUpdatePrice", {"request": rq})
    def air_booking_search(self, rq: dict):              return self._call("AirBookingSearch", {"request": rq})
    def air_booking_update_traveler_tsa_data(self, rq: dict):
        return self._call("AirBookingUpdateTravelerTSAData", {"request": rq})

    # ── NDC ──────────────────────────────────────────────────
    def air_booking_precheck_ndc(self, rq: dict):        return self._call("AirBookingPreCheckNDC", {"request": rq})

    # ── LowCost (Travelfusion) ───────────────────────────────
    def air_booking_precheck_lowcost_tf(self, rq: dict): return self._call("AirBookingPreCheckLowCostTf", {"request": rq})
    def air_booking_check_fee_lowcost_tf(self, rq: dict):return self._call("AirBookingCheckFeeLowCostTf", {"request": rq})
    def air_booking_ticketing_lowcost_tf(self, rq: dict):return self._call("AirBookingTicketingLowCostTf", {"request": rq})


client = AramixClient()
```

> **Verify the exact parameter name** (`request` vs `AirAvailRQ` vs `rq`) once against the live Test WSDL:
> ```python
> from app.integrations.aramix.client import get_zeep
> print(get_zeep().service.AirAvailSearch.__doc__)   # zeep prints the real signature
> ```
> Adjust the single `{"request": rq}` wrapper in `_call` call sites if the WSDL names the part differently. This is the only place that knowledge lives.

### 3e. `__init__.py`

```python
from .client import client, AramixClient           # noqa: F401
from .faults import AramixError, AramixWarning      # noqa: F401
from .constants import (                            # noqa: F401
    FlightProvider, FlightBookingState, TravelfusionStatus, IncludeNDC,
)
```

### 3f. `mappers.py` — the SOAP⇄DTO boundary

Only sketched here; fill field names from `http://ndoc.aramix.es` + saved Test envelopes. Rule: **business code never sees a zeep object.**

```python
"""SOAP <-> clean dict. Nothing else in the app imports zeep types."""
from datetime import datetime


def _iso(v):
    return v.isoformat() if isinstance(v, datetime) else v


def avail_rs_to_offers(rs, provider_hint=None) -> list[dict]:
    """AirAvailRS -> list of flat, frontend-safe offer dicts (one per AirPricingGroupOption)."""
    request_id = getattr(rs, "RequestID", None)
    avail = getattr(rs, "AirAvail", None)
    itineraries = {getattr(it, "ItineraryID", getattr(it, "AirItineraryID", None)): it
                  for it in (getattr(avail, "AirItineraries", None) or [])}
    offers = []
    for pg in (getattr(avail, "AirPricingGroups", None) or []):
        pg_id = getattr(pg, "PricingGroupID", None)
        deadline = getattr(pg, "TicketIssueDateLimit", None)
        for opt in (getattr(pg, "AirPricingGroupOptions", None) or []):
            priced = getattr(opt, "AirPricedItineraries", None) or []
            offers.append({
                "request_id": request_id,
                "pricing_group_id": pg_id,
                "pricing_group_option_id": getattr(opt, "PricingGroupOptionID", None),
                "itinerary_ids": [getattr(p, "ItineraryID", None) for p in priced],
                "marketing_carrier": getattr(opt, "MarketingCarrierCode", None),
                "provider": _detect_provider(opt, provider_hint),
                "is_fare_families": bool(getattr(opt, "IsFareFamilies", False)),
                "mandatory_tsa": bool(getattr(opt, "MandatoryTSAData", False)),
                "transit_usa": bool(getattr(opt, "TransitUSA", False)),
                "is_resident_destination": bool(getattr(avail, "IsResidentDestination", False)),
                "total_amount": _num(getattr(pg, "TotalAmount", None)),
                "total_agency_amount": _num(getattr(pg, "TotalAgencyAmount", None)),
                "currency": getattr(pg, "Currency", "EUR"),
                "ticket_issue_date_limit": _iso(deadline),
                "segments": _segments_from(priced, itineraries),
                "baggage": _baggage_from(priced),
                "taxes": _taxes_from(pg),
            })
    return offers


def booking_rs_to_dict(rs) -> dict:
    """AirBookingRS -> {booking, travelers[], segments[], warnings[], amount_difference}."""
    b = getattr(rs, "AirBooking", None)
    return {
        "request_id": getattr(rs, "RequestID", None),
        "amount_difference": _num(getattr(rs, "AmountDifference", None)),
        "aramix_booking_id": getattr(b, "BookingID", getattr(b, "IdAereoReserva", None)),
        "booking_reference": getattr(b, "BookingReference", None),   # locator / PNR
        "amount_total": _num(getattr(b, "TotalAmount", None)),
        "amount_agency": _num(getattr(b, "TotalAgencyAmount", None)),
        "currency": getattr(b, "Currency", "EUR"),
        "ticket_issue_date_limit": _iso(getattr(b, "TicketIssueDateLimit", None)),
        "travelers": _travelers_from(b),   # incl. ticket_number once issued
        "segments": _booking_segments_from(b),
    }


def dto_to_air_booking_rq(offer: dict, travelers: list[dict], *, payment_form: str,
                          precheck_id=None, luggage_request_id=None,
                          fare_families_request_id=None, fare_families_description=None,
                          residents: bool = False) -> dict:
    """Clean input -> AirBookingRQ dict for AirBookingCreate / CheckFee."""
    rq = {
        "RequestID": offer["request_id"],
        "PricingGroupID": offer["pricing_group_id"],
        "PricingGroupOptionID": offer["pricing_group_option_id"],
        "ItineraryIDs": offer["itinerary_ids"],
        "PaymentForm": payment_form,
        "Travelers": [_traveler_to_soap(t, residents=residents) for t in travelers],
    }
    if precheck_id:
        rq["PreCheckNDCID"] = precheck_id                 # NDC
    if luggage_request_id:
        rq["LuggageRequestID"] = luggage_request_id       # LowCost
    if fare_families_request_id:
        rq["FareFamiliesBooking"] = True
        rq["FareFamiliesRequestID"] = fare_families_request_id
        rq["FareFamiliesDescription"] = fare_families_description or []
    return rq


# --- tiny helpers -------------------------------------------------------------
def _num(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None

def _detect_provider(opt, hint):
    ft = (getattr(opt, "FareType", "") or "").lower()
    if "ndc" in ft:      return "ndc"
    if "lowcost" in ft or "low cost" in ft:  return "lowcost"
    return hint or "amadeus"

# _segments_from / _baggage_from / _taxes_from / _travelers_from /
# _booking_segments_from / _traveler_to_soap : fill from ndoc.aramix.es
```

---

## 4. Models — append to `app/models.py`

Paste after the MOT block, same style (`str, enum.Enum`, `generate_uuid`, `Enum(...)` columns). `Base.metadata.create_all` in `app/app.py` lifespan creates these automatically on next boot — **no migration block needed** because they are brand‑new tables.

```python
# ════════════════════════════════════════
#  FLIGHTS (Aramix / Servivuelo)
# ════════════════════════════════════════
class FlightSearchType(str, enum.Enum):
    ONEWAY = "ONEWAY"
    RETURN = "RETURN"
    MULTI = "MULTI"
    CALENDAR = "CALENDAR"


class FlightProviderEnum(str, enum.Enum):
    AMADEUS = "amadeus"
    NDC = "ndc"
    LOWCOST = "lowcost"


class FlightBookingStateEnum(str, enum.Enum):
    DRAFT = "DRAFT"
    CREATED = "CREATED"
    PRICE_CHANGED = "PRICE_CHANGED"
    MARKED_TO_TICKETING = "MARKED_TO_TICKETING"
    TICKETED = "TICKETED"
    PENDING = "PENDING"
    CANCELLED = "CANCELLED"
    TICKETS_CANCELLED = "TICKETS_CANCELLED"
    FAILED = "FAILED"


class FlightSearch(Base):
    __tablename__ = "flight_searches"

    id               = Column(String, primary_key=True, default=generate_uuid)
    request_id       = Column(String, index=True, nullable=True)   # Aramix RequestID
    search_type      = Column(Enum(FlightSearchType), default=FlightSearchType.RETURN)
    origin           = Column(String(8), nullable=True)
    destination      = Column(String(8), nullable=True)
    segments_json    = Column(Text, nullable=True)
    pax_json         = Column(Text, nullable=True)
    include_lowcost  = Column(Boolean, default=False)
    include_ndc      = Column(String(12), default="SinNDC")
    trip_id          = Column(String, ForeignKey("trips.id", ondelete="SET NULL"), nullable=True)
    created_by       = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())
    expires_at       = Column(DateTime(timezone=True), nullable=True)

    offers = relationship("FlightOffer", back_populates="search", cascade="all, delete-orphan")


class FlightOffer(Base):
    __tablename__ = "flight_offers"

    id                       = Column(String, primary_key=True, default=generate_uuid)
    search_id                = Column(String, ForeignKey("flight_searches.id", ondelete="CASCADE"), nullable=False)
    request_id               = Column(String, index=True, nullable=True)
    pricing_group_id         = Column(String, nullable=True)
    pricing_group_option_id  = Column(String, nullable=True)
    itinerary_ids_json       = Column(Text, nullable=True)
    marketing_carrier        = Column(String(8), nullable=True)
    provider                 = Column(Enum(FlightProviderEnum), default=FlightProviderEnum.AMADEUS)
    fare_type                = Column(String(40), nullable=True)
    is_fare_families         = Column(Boolean, default=False)
    is_resident_destination  = Column(Boolean, default=False)
    mandatory_tsa            = Column(Boolean, default=False)
    transit_usa              = Column(Boolean, default=False)
    total_amount             = Column(Float, nullable=True)
    total_agency_amount      = Column(Float, nullable=True)
    currency                 = Column(String(3), default="EUR")
    taxes_json               = Column(Text, nullable=True)
    baggage_json             = Column(Text, nullable=True)
    segments_json            = Column(Text, nullable=True)      # clean, human-readable
    ticket_issue_date_limit  = Column(DateTime(timezone=True), nullable=True)
    created_at               = Column(DateTime(timezone=True), server_default=func.now())

    search   = relationship("FlightSearch", back_populates="offers")
    bookings = relationship("FlightBooking", back_populates="offer")


class FlightBooking(Base):
    __tablename__ = "flight_bookings"

    id                            = Column(String, primary_key=True, default=generate_uuid)
    offer_id                      = Column(String, ForeignKey("flight_offers.id", ondelete="SET NULL"), nullable=True)
    search_id                     = Column(String, ForeignKey("flight_searches.id", ondelete="SET NULL"), nullable=True)
    aramix_booking_id             = Column(String, index=True, nullable=True)   # BookingID / IdAereoReserva
    booking_reference             = Column(String, index=True, nullable=True)   # locator / PNR
    provider                      = Column(Enum(FlightProviderEnum), default=FlightProviderEnum.AMADEUS)
    state                         = Column(Enum(FlightBookingStateEnum), default=FlightBookingStateEnum.DRAFT)
    travelfusion_status           = Column(String(4), nullable=True)            # LCE / LCC / LCP
    amount_total                  = Column(Float, nullable=True)
    amount_agency                 = Column(Float, nullable=True)
    currency                      = Column(String(3), default="EUR")
    amount_difference             = Column(Float, nullable=True)                # W001 / DiferencialRealExistente
    payment_form                  = Column(String(8), default="SAL")
    precheck_id                   = Column(String, nullable=True)               # PreCheckNDCID / LowCostPreReserveID
    luggage_request_id            = Column(String, nullable=True)
    fare_families_request_id      = Column(String, nullable=True)
    fare_families_description_json= Column(Text, nullable=True)
    ticket_issue_date_limit       = Column(DateTime(timezone=True), nullable=True)
    is_resident                   = Column(Boolean, default=False)
    trip_id                       = Column(String, ForeignKey("trips.id", ondelete="SET NULL"), nullable=True)
    we_travel_booking_id          = Column(String, ForeignKey("bookings.id", ondelete="SET NULL"), nullable=True)
    mot_booking_id                = Column(String, ForeignKey("mot_bookings.id", ondelete="SET NULL"), nullable=True)
    created_by                    = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at                    = Column(DateTime(timezone=True), server_default=func.now())
    updated_at                    = Column(DateTime(timezone=True), onupdate=func.now())

    offer     = relationship("FlightOffer", back_populates="bookings")
    travelers = relationship("FlightTraveler", back_populates="booking", cascade="all, delete-orphan")
    segments  = relationship("FlightSegment", back_populates="booking", cascade="all, delete-orphan")
    events    = relationship("FlightBookingEvent", back_populates="booking", cascade="all, delete-orphan")


class FlightTraveler(Base):
    __tablename__ = "flight_travelers"

    id                     = Column(String, primary_key=True, default=generate_uuid)
    flight_booking_id      = Column(String, ForeignKey("flight_bookings.id", ondelete="CASCADE"), nullable=False)
    traveler_id            = Column(Integer, nullable=False)     # 1..n, matches Aramix TravelerID
    type                   = Column(String(8), nullable=True)    # ADT / CHD / INF
    title                  = Column(String(8), nullable=True)
    first_name             = Column(String(100), nullable=True)
    last_name              = Column(String(100), nullable=True)
    document_type          = Column(String(16), nullable=True)
    document_number        = Column(String(40), nullable=True)
    birth_date             = Column(String(10), nullable=True)
    email                  = Column(String(200), nullable=True)
    phone                  = Column(String(60), nullable=True)   # Type|IntlCode|AreaCode|Number|Ext
    is_resident            = Column(Boolean, default=False)
    resident_document_type = Column(String(16), nullable=True)
    resident_city_code     = Column(String(16), nullable=True)
    tsa_data_json          = Column(Text, nullable=True)
    baggage_selection_json = Column(Text, nullable=True)
    ticket_number          = Column(String(40), nullable=True)
    ticket_amount          = Column(Float, nullable=True)
    tax_amount             = Column(Float, nullable=True)
    fee_amount             = Column(Float, nullable=True)

    booking = relationship("FlightBooking", back_populates="travelers")


class FlightSegment(Base):
    __tablename__ = "flight_segments"

    id                 = Column(String, primary_key=True, default=generate_uuid)
    flight_booking_id  = Column(String, ForeignKey("flight_bookings.id", ondelete="CASCADE"), nullable=False)
    segment_number     = Column(Integer, nullable=True)
    origin             = Column(String(8), nullable=True)
    destination        = Column(String(8), nullable=True)
    departure_dt       = Column(DateTime(timezone=True), nullable=True)
    arrival_dt         = Column(DateTime(timezone=True), nullable=True)
    marketing_carrier  = Column(String(8), nullable=True)
    operating_carrier  = Column(String(8), nullable=True)
    flight_number      = Column(String(12), nullable=True)
    cabin_class        = Column(String(8), nullable=True)
    cabin_type         = Column(String(24), nullable=True)
    fare_code          = Column(String(24), nullable=True)
    legs_json          = Column(Text, nullable=True)          # incl. technical stops

    booking = relationship("FlightBooking", back_populates="segments")


class FlightBookingEvent(Base):
    __tablename__ = "flight_booking_events"

    id                 = Column(String, primary_key=True, default=generate_uuid)
    flight_booking_id  = Column(String, ForeignKey("flight_bookings.id", ondelete="CASCADE"), nullable=True)
    method             = Column(String(48), nullable=False)   # AirBookingCreate ...
    request_id         = Column(String, nullable=True)
    direction          = Column(String(8), default="call")
    warnings_json      = Column(Text, nullable=True)
    error_code         = Column(String(24), nullable=True)
    error_message      = Column(Text, nullable=True)
    raw_request_ref    = Column(String, nullable=True)        # log pointer, NOT the XML
    raw_response_ref   = Column(String, nullable=True)
    created_at         = Column(DateTime(timezone=True), server_default=func.now())

    booking = relationship("FlightBooking", back_populates="events")


class AramixAirport(Base):
    __tablename__ = "aramix_airports"

    iata       = Column(String(8), primary_key=True)
    name       = Column(String(160), nullable=True)
    is_city    = Column(Boolean, default=False)
    country    = Column(String(80), nullable=True)
    active     = Column(Boolean, default=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AramixMunicipalCode(Base):
    __tablename__ = "aramix_municipal_codes"

    code       = Column(String(16), primary_key=True)
    name       = Column(String(160), nullable=True)
    iata       = Column(String(8), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
```

> `mot_booking_id` FK on `FlightBooking` is the clean link back to the existing MOT flow. `MOTBooking` keeps its `selected_flights_json` for the lightweight display snapshot; the authoritative flight record is the `flight_bookings` row.

---

## 5. Schemas — new file `app/schemas/flight_schemas.py`

Then add one line to `app/schemas/__init__.py`:

```python
from .flight_schemas import *      # noqa: F401,F403
```

```python
from pydantic import BaseModel, Field
from typing import List, Optional, Literal
from datetime import date, datetime


# ── search ───────────────────────────────────────────────
class FlightSegmentIn(BaseModel):
    origin: str = Field(..., min_length=3, max_length=3)
    destination: str = Field(..., min_length=3, max_length=3)
    departure_date: date


class FlightPaxIn(BaseModel):
    adults: int = Field(1, ge=1, le=9)
    children: int = Field(0, ge=0, le=8)
    infants: int = Field(0, ge=0, le=8)


class FlightSearchRequest(BaseModel):
    segments: List[FlightSegmentIn] = Field(..., min_length=1, max_length=6)
    pax: FlightPaxIn = FlightPaxIn()
    include_lowcost: bool = False
    include_ndc: Literal["SinNDC", "ConNDC", "SoloNDC"] = "SinNDC"
    trip_id: Optional[str] = None


class FlightOfferOut(BaseModel):
    id: str
    provider: str
    marketing_carrier: Optional[str] = None
    total_amount: Optional[float] = None
    total_agency_amount: Optional[float] = None
    currency: str = "EUR"
    is_fare_families: bool = False
    is_resident_destination: bool = False
    mandatory_tsa: bool = False
    transit_usa: bool = False
    ticket_issue_date_limit: Optional[datetime] = None
    segments: list = []
    baggage: list = []
    taxes: list = []

    model_config = {"from_attributes": True}


class FlightSearchResponse(BaseModel):
    search_id: str
    request_id: Optional[str] = None
    offers: List[FlightOfferOut] = []


# ── booking ──────────────────────────────────────────────
class FlightTravelerIn(BaseModel):
    traveler_id: int = Field(..., ge=1)
    type: Literal["ADT", "CHD", "INF"]
    title: Optional[str] = None
    first_name: str
    last_name: str
    birth_date: Optional[str] = None            # YYYY-MM-DD
    document_type: Optional[str] = None
    document_number: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None                 # Type|IntlCode|AreaCode|Number|Ext
    is_resident: bool = False
    resident_document_type: Optional[str] = None
    resident_city_code: Optional[str] = None
    baggage_selection: Optional[list] = None


class FlightBookingCreateRequest(BaseModel):
    offer_id: str
    travelers: List[FlightTravelerIn] = Field(..., min_length=1)
    payment_form: Optional[str] = None          # defaults to settings.ARAMIX_PAYMENT_FORM
    fare_families_description: Optional[List[str]] = None
    trip_id: Optional[str] = None
    mot_booking_id: Optional[str] = None
    we_travel_booking_id: Optional[str] = None


class MarkToTicketingRequest(BaseModel):
    accept_amount_difference: Optional[float] = None   # W001_DIFFEMB two-step


class UpdatePriceRequest(BaseModel):
    accept: bool = False
    agency_net_amount: Optional[float] = None          # ImporteNetoAgencia (2nd call)


class FlightBookingOut(BaseModel):
    id: str
    provider: str
    state: str
    aramix_booking_id: Optional[str] = None
    booking_reference: Optional[str] = None
    travelfusion_status: Optional[str] = None
    amount_total: Optional[float] = None
    amount_agency: Optional[float] = None
    currency: str = "EUR"
    amount_difference: Optional[float] = None
    ticket_issue_date_limit: Optional[datetime] = None
    travelers: list = []
    segments: list = []

    model_config = {"from_attributes": True}
```

---

## 6. CRUD — new file `app/flights_crud.py`

Mirrors the `crud.py` static‑method style; pure persistence, no SOAP.

```python
import json
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session

from . import models


def _dumps(v):
    return json.dumps(v) if v is not None else None


class FlightSearchCRUD:
    @staticmethod
    def create(db: Session, *, request_id, search_type, origin, destination,
               segments, pax, include_lowcost, include_ndc, trip_id=None, created_by=None):
        row = models.FlightSearch(
            request_id=request_id, search_type=search_type, origin=origin, destination=destination,
            segments_json=_dumps(segments), pax_json=_dumps(pax),
            include_lowcost=include_lowcost, include_ndc=include_ndc,
            trip_id=trip_id, created_by=created_by,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=20),
        )
        db.add(row); db.flush()
        return row

    @staticmethod
    def get(db: Session, search_id: str):
        return db.query(models.FlightSearch).filter(models.FlightSearch.id == search_id).first()


class FlightOfferCRUD:
    @staticmethod
    def bulk_create(db: Session, search_id: str, offers: list[dict]) -> list[models.FlightOffer]:
        rows = []
        for o in offers:
            row = models.FlightOffer(
                search_id=search_id,
                request_id=o.get("request_id"),
                pricing_group_id=o.get("pricing_group_id"),
                pricing_group_option_id=o.get("pricing_group_option_id"),
                itinerary_ids_json=_dumps(o.get("itinerary_ids")),
                marketing_carrier=o.get("marketing_carrier"),
                provider=o.get("provider", "amadeus"),
                fare_type=o.get("fare_type"),
                is_fare_families=bool(o.get("is_fare_families")),
                is_resident_destination=bool(o.get("is_resident_destination")),
                mandatory_tsa=bool(o.get("mandatory_tsa")),
                transit_usa=bool(o.get("transit_usa")),
                total_amount=o.get("total_amount"),
                total_agency_amount=o.get("total_agency_amount"),
                currency=o.get("currency", "EUR"),
                taxes_json=_dumps(o.get("taxes")),
                baggage_json=_dumps(o.get("baggage")),
                segments_json=_dumps(o.get("segments")),
                ticket_issue_date_limit=o.get("ticket_issue_date_limit"),
            )
            db.add(row); rows.append(row)
        db.flush()
        return rows

    @staticmethod
    def get(db: Session, offer_id: str):
        return db.query(models.FlightOffer).filter(models.FlightOffer.id == offer_id).first()

    @staticmethod
    def list_for_search(db: Session, search_id: str):
        return db.query(models.FlightOffer).filter(models.FlightOffer.search_id == search_id).all()


class FlightBookingCRUD:
    @staticmethod
    def create_from_offer(db: Session, offer: models.FlightOffer, *, provider, payment_form,
                          created_by=None, **links):
        row = models.FlightBooking(
            offer_id=offer.id, search_id=offer.search_id, provider=provider,
            state=models.FlightBookingStateEnum.DRAFT, payment_form=payment_form,
            currency=offer.currency, created_by=created_by,
            trip_id=links.get("trip_id"),
            we_travel_booking_id=links.get("we_travel_booking_id"),
            mot_booking_id=links.get("mot_booking_id"),
        )
        db.add(row); db.flush()
        return row

    @staticmethod
    def get(db: Session, booking_id: str):
        return db.query(models.FlightBooking).filter(models.FlightBooking.id == booking_id).first()

    @staticmethod
    def apply_booking_dict(db: Session, booking: models.FlightBooking, data: dict):
        """Persist every ID/amount Aramix returned. Never store raw XML here."""
        booking.aramix_booking_id = data.get("aramix_booking_id") or booking.aramix_booking_id
        booking.booking_reference = data.get("booking_reference") or booking.booking_reference
        booking.amount_total = data.get("amount_total", booking.amount_total)
        booking.amount_agency = data.get("amount_agency", booking.amount_agency)
        if data.get("currency"):
            booking.currency = data["currency"]
        if data.get("amount_difference") is not None:
            booking.amount_difference = data["amount_difference"]
        if data.get("ticket_issue_date_limit"):
            booking.ticket_issue_date_limit = data["ticket_issue_date_limit"]
        db.flush()

    @staticmethod
    def set_state(db: Session, booking: models.FlightBooking, state, **extra):
        booking.state = state
        for k, v in extra.items():
            setattr(booking, k, v)
        db.flush()


class FlightTravelerCRUD:
    @staticmethod
    def replace(db: Session, booking_id: str, travelers: list[dict]):
        db.query(models.FlightTraveler).filter(
            models.FlightTraveler.flight_booking_id == booking_id
        ).delete()
        for t in travelers:
            db.add(models.FlightTraveler(flight_booking_id=booking_id, **{
                k: t.get(k) for k in (
                    "traveler_id", "type", "title", "first_name", "last_name", "document_type",
                    "document_number", "birth_date", "email", "phone", "is_resident",
                    "resident_document_type", "resident_city_code", "ticket_number",
                    "ticket_amount", "tax_amount", "fee_amount",
                )
            }))
        db.flush()


class FlightSegmentCRUD:
    @staticmethod
    def replace(db: Session, booking_id: str, segments: list[dict]):
        db.query(models.FlightSegment).filter(
            models.FlightSegment.flight_booking_id == booking_id
        ).delete()
        for s in segments:
            db.add(models.FlightSegment(flight_booking_id=booking_id, legs_json=_dumps(s.get("legs")), **{
                k: s.get(k) for k in (
                    "segment_number", "origin", "destination", "departure_dt", "arrival_dt",
                    "marketing_carrier", "operating_carrier", "flight_number",
                    "cabin_class", "cabin_type", "fare_code",
                )
            }))
        db.flush()


class FlightBookingEventCRUD:
    @staticmethod
    def log(db: Session, *, method, flight_booking_id=None, request_id=None,
            warnings=None, error_code=None, error_message=None,
            raw_request_ref=None, raw_response_ref=None):
        db.add(models.FlightBookingEvent(
            method=method, flight_booking_id=flight_booking_id, request_id=request_id,
            warnings_json=_dumps([{"code": w.code, "message": w.message} for w in (warnings or [])]),
            error_code=error_code, error_message=error_message,
            raw_request_ref=raw_request_ref, raw_response_ref=raw_response_ref,
        ))
        db.flush()


class AramixAirportCRUD:
    @staticmethod
    def upsert_many(db: Session, airports: list[dict]):
        for a in airports:
            row = db.query(models.AramixAirport).filter(models.AramixAirport.iata == a["iata"]).first()
            if row is None:
                row = models.AramixAirport(iata=a["iata"]); db.add(row)
            row.name = a.get("name"); row.is_city = bool(a.get("is_city"))
            row.country = a.get("country"); row.active = bool(a.get("active", True))
        db.flush()

    @staticmethod
    def search(db: Session, q: str, limit: int = 20):
        like = f"%{q.upper()}%"
        return (db.query(models.AramixAirport)
                  .filter(models.AramixAirport.active.is_(True))
                  .filter((models.AramixAirport.iata.ilike(like)) | (models.AramixAirport.name.ilike(like)))
                  .limit(limit).all())
```

---

## 7. Service — new file `app/flights_service.py`

All Aramix calls, the state machine, provider branching, `W001` handshake, realtime events. `db.commit()` then `enqueue_and_broadcast(...)`, exactly like `BookingService`.

```python
import json
import logging

from sqlalchemy.orm import Session

from . import models
from .config import settings
from .flights_crud import (
    FlightSearchCRUD, FlightOfferCRUD, FlightBookingCRUD, FlightTravelerCRUD,
    FlightSegmentCRUD, FlightBookingEventCRUD, AramixAirportCRUD,
)
from .integrations.aramix import client as aramix, AramixError
from .integrations.aramix.constants import (
    FlightProvider, WARN_PRICE_DIFF,
)
from .integrations.aramix import mappers
from .integrations.aramix.faults import collect_warnings, price_diff_warning
from .realtime.publisher import enqueue_and_broadcast

logger = logging.getLogger(__name__)

S = models.FlightBookingStateEnum


class FlightSearchService:
    @staticmethod
    def search(db: Session, req, *, user_id=None) -> dict:
        pax = {"adults": req.pax.adults, "children": req.pax.children, "infants": req.pax.infants}
        segments = [s.model_dump() for s in req.segments]
        search_type = ("MULTI" if len(segments) > 2 else
                       "RETURN" if len(segments) == 2 else "ONEWAY")

        rq = _build_avail_rq(segments, pax, req.include_lowcost, req.include_ndc)
        rs = aramix.air_avail_search(rq)                       # raises AramixError on .Error
        offers = mappers.avail_rs_to_offers(rs)

        search = FlightSearchCRUD.create(
            db, request_id=(offers[0]["request_id"] if offers else getattr(rs, "RequestID", None)),
            search_type=search_type, origin=segments[0]["origin"],
            destination=segments[0]["destination"], segments=segments, pax=pax,
            include_lowcost=req.include_lowcost, include_ndc=req.include_ndc,
            trip_id=req.trip_id, created_by=user_id,
        )
        rows = FlightOfferCRUD.bulk_create(db, search.id, offers)
        FlightBookingEventCRUD.log(db, method="AirAvailSearch", request_id=search.request_id)
        db.commit()
        return {"search_id": search.id, "request_id": search.request_id, "offers": rows}

    @staticmethod
    def fare_families(db: Session, search_id: str, offer_id: str) -> dict:
        offer = FlightOfferCRUD.get(db, offer_id)
        if not offer or not offer.is_fare_families:
            raise AramixError("N/A", "Offer has no fare families")
        rq = {"AvailRequestID": offer.request_id, "PricingGroupID": offer.pricing_group_id,
              "ItinerariesID": json.loads(offer.itinerary_ids_json or "[]")}
        rs = aramix.air_avail_get_fare_families(rq)
        FlightBookingEventCRUD.log(db, method="AirAvailGetFareFamilies", request_id=offer.request_id)
        db.commit()
        return mappers.fare_families_rs_to_options(rs)         # add this mapper


class FlightBookingService:
    # ── CREATE ────────────────────────────────────────────────
    @staticmethod
    def create(db: Session, req, *, user_id=None) -> models.FlightBooking:
        offer = FlightOfferCRUD.get(db, req.offer_id)
        if offer is None:
            raise AramixError("N/A", "Unknown offer_id")
        provider = offer.provider.value if hasattr(offer.provider, "value") else str(offer.provider)
        payment_form = req.payment_form or settings.ARAMIX_PAYMENT_FORM
        travelers = [t.model_dump() for t in req.travelers]

        booking = FlightBookingCRUD.create_from_offer(
            db, offer, provider=provider, payment_form=payment_form, created_by=user_id,
            trip_id=req.trip_id, we_travel_booking_id=req.we_travel_booking_id,
            mot_booking_id=req.mot_booking_id,
        )

        offer_dict = _offer_row_to_dict(offer)
        precheck_id = luggage_request_id = None

        if provider == FlightProvider.NDC.value:
            pre = aramix.air_booking_precheck_ndc(_precheck_ndc_rq(offer_dict, travelers))
            precheck_id = getattr(pre, "RequestID", None)
            FlightBookingCRUD.set_state(db, booking, booking.state, precheck_id=precheck_id)
            FlightBookingEventCRUD.log(db, method="AirBookingPreCheckNDC",
                                       flight_booking_id=booking.id, request_id=precheck_id)

        elif provider == FlightProvider.LOWCOST.value:
            pre = aramix.air_booking_precheck_lowcost_tf(_precheck_lc_rq(offer_dict, travelers))
            luggage_request_id = getattr(pre, "RequestID", None) or getattr(pre, "LuggageRequestID", None)
            fee_rq = mappers.dto_to_air_booking_rq(offer_dict, travelers, payment_form=payment_form,
                                                   luggage_request_id=luggage_request_id)
            aramix.air_booking_check_fee_lowcost_tf(fee_rq)
            FlightBookingCRUD.set_state(db, booking, booking.state,
                                        luggage_request_id=luggage_request_id, precheck_id=luggage_request_id)
            FlightBookingEventCRUD.log(db, method="AirBookingCheckFeeLowCostTf",
                                       flight_booking_id=booking.id, request_id=luggage_request_id)

        create_rq = mappers.dto_to_air_booking_rq(
            offer_dict, travelers, payment_form=payment_form,
            precheck_id=precheck_id, luggage_request_id=luggage_request_id,
            fare_families_request_id=(offer.request_id if req.fare_families_description else None),
            fare_families_description=req.fare_families_description,
            residents=any(t.get("is_resident") for t in travelers),
        )
        rs = aramix.air_booking_create(create_rq)
        data = mappers.booking_rs_to_dict(rs)
        warnings = collect_warnings(rs)

        FlightBookingCRUD.apply_booking_dict(db, booking, data)
        FlightTravelerCRUD.replace(db, booking.id, data.get("travelers") or travelers)
        FlightSegmentCRUD.replace(db, booking.id, data.get("segments") or [])

        issued = bool(data.get("travelers") and any(t.get("ticket_number") for t in data["travelers"]))
        new_state = S.TICKETED if issued else S.CREATED
        FlightBookingCRUD.set_state(db, booking, new_state)
        FlightBookingEventCRUD.log(db, method="AirBookingCreate", flight_booking_id=booking.id,
                                   request_id=data.get("request_id"), warnings=warnings)
        db.commit()
        _broadcast(db, booking, "created")
        return booking

    # ── MARK TO TICKETING (Amadeus; W001 two-step) ────────────
    @staticmethod
    def mark_to_ticketing(db: Session, booking_id: str, accept_amount_difference=None) -> models.FlightBooking:
        booking = _require(db, booking_id)
        rq = {"BookingID": booking.aramix_booking_id}
        if accept_amount_difference is not None:
            rq["AmountDifference"] = accept_amount_difference        # step 2 of the handshake
        rs = aramix.air_booking_mark_to_ticketing(rq)
        warnings = collect_warnings(rs)
        data = mappers.booking_rs_to_dict(rs)

        if price_diff_warning(warnings) and accept_amount_difference is None:
            FlightBookingCRUD.set_state(db, booking, S.PRICE_CHANGED,
                                        amount_difference=data.get("amount_difference"))
            FlightBookingEventCRUD.log(db, method="AirBookingMarkToTicketing",
                                       flight_booking_id=booking.id, warnings=warnings)
            db.commit()
            _broadcast(db, booking, "price_changed")
            # optional auto-accept when within configured tolerance
            delta = data.get("amount_difference") or 0
            if 0 < delta <= settings.ARAMIX_MAX_PRICE_DIFF:
                return FlightBookingService.mark_to_ticketing(db, booking_id, accept_amount_difference=delta)
            return booking

        FlightBookingCRUD.apply_booking_dict(db, booking, data)
        issued = any((t.get("ticket_number") for t in (data.get("travelers") or [])))
        FlightBookingCRUD.set_state(db, booking, S.TICKETED if issued else S.MARKED_TO_TICKETING)
        if data.get("travelers"):
            FlightTravelerCRUD.replace(db, booking.id, data["travelers"])
        FlightBookingEventCRUD.log(db, method="AirBookingMarkToTicketing",
                                   flight_booking_id=booking.id, warnings=warnings)
        db.commit()
        _broadcast(db, booking, "ticketed" if issued else "marked_to_ticketing")
        return booking

    # ── TICKETING (NDC deferred / LowCost) ───────────────────
    @staticmethod
    def ticketing(db: Session, booking_id: str) -> models.FlightBooking:
        booking = _require(db, booking_id)
        provider = booking.provider.value if hasattr(booking.provider, "value") else str(booking.provider)

        if provider == FlightProvider.LOWCOST.value:
            rq = {"LowCostPreReserveID": booking.precheck_id}
            rs = aramix.air_booking_ticketing_lowcost_tf(rq)
            status = (getattr(rs, "BookingStatusTravelfusion", None) or "").strip()
            mapping = {"Succeeded": ("LCE", S.TICKETED), "Failed": ("LCC", S.CANCELLED),
                       "Unconfirmed": ("LCP", S.PENDING)}
            tf, state = mapping.get(status, ("LCP", S.PENDING))
            data = mappers.booking_rs_to_dict(rs)
            FlightBookingCRUD.apply_booking_dict(db, booking, data)
            if data.get("travelers"):
                FlightTravelerCRUD.replace(db, booking.id, data["travelers"])
            FlightBookingCRUD.set_state(db, booking, state, travelfusion_status=tf)
            FlightBookingEventCRUD.log(db, method="AirBookingTicketingLowCostTf",
                                       flight_booking_id=booking.id)
            db.commit()
            _broadcast(db, booking, {"LCE": "ticketed", "LCC": "failed", "LCP": "pending"}[tf])
            return booking

        # NDC deferred
        rq = {"BookingID": booking.aramix_booking_id}
        rs = aramix.air_booking_ticketing(rq)
        data = mappers.booking_rs_to_dict(rs)
        FlightBookingCRUD.apply_booking_dict(db, booking, data)
        if data.get("travelers"):
            FlightTravelerCRUD.replace(db, booking.id, data["travelers"])
        FlightBookingCRUD.set_state(db, booking, S.TICKETED)
        FlightBookingEventCRUD.log(db, method="AirBookingTicketing", flight_booking_id=booking.id)
        db.commit()
        _broadcast(db, booking, "ticketed")
        return booking

    # ── UPDATE PRICE (Amadeus 2-call) ────────────────────────
    @staticmethod
    def update_price(db: Session, booking_id: str, *, accept=False, agency_net_amount=None):
        booking = _require(db, booking_id)
        rq = {"IdAereoReserva": booking.aramix_booking_id}
        if accept:
            rq["DiferencialPermitido"] = booking.amount_difference
            rq["ImporteNetoAgencia"] = agency_net_amount
        rs = aramix.air_booking_update_price(rq)
        diff = getattr(rs, "DiferencialRealExistente", None)
        data = mappers.booking_rs_to_dict(rs)
        if diff and not accept:
            FlightBookingCRUD.set_state(db, booking, S.PRICE_CHANGED, amount_difference=float(diff))
        else:
            FlightBookingCRUD.apply_booking_dict(db, booking, data)
        FlightBookingEventCRUD.log(db, method="AirBookingUpdatePrice", flight_booking_id=booking.id)
        db.commit()
        _broadcast(db, booking, "price_updated")
        return booking

    # ── CANCEL ───────────────────────────────────────────────
    @staticmethod
    def cancel(db: Session, booking_id: str) -> models.FlightBooking:
        booking = _require(db, booking_id)
        if booking.state == S.TICKETED:
            raise AramixError("N/A", "Booking is ticketed — use cancel-tickets")
        aramix.air_booking_cancel({"BookingID": booking.aramix_booking_id})
        FlightBookingCRUD.set_state(db, booking, S.CANCELLED)
        FlightBookingEventCRUD.log(db, method="AirBookingCancel", flight_booking_id=booking.id)
        db.commit()
        _broadcast(db, booking, "cancelled")
        return booking

    @staticmethod
    def cancel_tickets(db: Session, booking_id: str) -> models.FlightBooking:
        booking = _require(db, booking_id)
        aramix.air_booking_cancel_tickets({"BookingID": booking.aramix_booking_id})
        FlightBookingCRUD.set_state(db, booking, S.TICKETS_CANCELLED)
        FlightBookingEventCRUD.log(db, method="AirBookingCancelTickets", flight_booking_id=booking.id)
        db.commit()
        _broadcast(db, booking, "tickets_cancelled")
        return booking


# ── helpers ──────────────────────────────────────────────────
def _require(db, booking_id):
    b = FlightBookingCRUD.get(db, booking_id)
    if b is None:
        raise AramixError("N/A", "Unknown flight booking")
    return b


def _broadcast(db, booking, action):
    enqueue_and_broadcast(db, f"flight.booking.{action}", {
        "id": booking.id, "state": booking.state.value if hasattr(booking.state, "value") else booking.state,
        "provider": booking.provider.value if hasattr(booking.provider, "value") else booking.provider,
        "booking_reference": booking.booking_reference,
        "aramix_booking_id": booking.aramix_booking_id,
        "amount_total": booking.amount_total, "amount_difference": booking.amount_difference,
        "travelfusion_status": booking.travelfusion_status,
        "trip_id": booking.trip_id, "mot_booking_id": booking.mot_booking_id,
    })


def _offer_row_to_dict(o: models.FlightOffer) -> dict:
    return {
        "request_id": o.request_id, "pricing_group_id": o.pricing_group_id,
        "pricing_group_option_id": o.pricing_group_option_id,
        "itinerary_ids": json.loads(o.itinerary_ids_json or "[]"),
        "marketing_carrier": o.marketing_carrier, "currency": o.currency,
    }


def _build_avail_rq(segments, pax, include_lowcost, include_ndc):
    travelers, tid = [], 1
    for _ in range(pax["adults"]):
        travelers.append({"TravelerType": "Adult", "TravelerID": tid}); tid += 1
    for _ in range(pax["children"]):
        travelers.append({"TravelerType": "Child", "TravelerID": tid}); tid += 1
    for _ in range(pax["infants"]):
        travelers.append({"TravelerType": "Infant", "TravelerID": tid}); tid += 1
    return {
        "FlightSegments": [
            {"Origin": s["origin"], "Destination": s["destination"],
             "DepartureDate": s["departure_date"].isoformat() if hasattr(s["departure_date"], "isoformat") else s["departure_date"]}
            for s in segments
        ],
        "Travelers": travelers,
        "IncludeLowCost": include_lowcost,
        "IncludeNDC": include_ndc,
    }


def _precheck_ndc_rq(offer_dict, travelers):
    return {"RequestID": offer_dict["request_id"], "PricingGroupID": offer_dict["pricing_group_id"],
            "PricingGroupOptionID": offer_dict["pricing_group_option_id"],
            "ItineraryIDs": offer_dict["itinerary_ids"]}


def _precheck_lc_rq(offer_dict, travelers):
    return {"RequestID": offer_dict["request_id"], "PricingGroupID": offer_dict["pricing_group_id"],
            "PricingGroupOptionID": offer_dict["pricing_group_option_id"],
            "ItineraryIDs": offer_dict["itinerary_ids"]}
```

---

## 8. Router — new file `app/routers/flights.py`

Same shape as `app/routers/mot.py` (self‑contained prefix, registered in `app.py`). Auth deps follow the rest of `we_travel_service`.

```python
import logging
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db_config import get_db
from ..middleware.auth import require_admin, require_roles, get_current_user
from .. import schemas
from ..flights_service import FlightSearchService, FlightBookingService
from ..flights_crud import FlightBookingCRUD, AramixAirportCRUD
from ..integrations.aramix import AramixError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/flights", tags=["Flights (Aramix)"])

staff = require_roles("admin", "manager", "staff")


def _handle(fn):
    try:
        return fn()
    except AramixError as e:
        # E001_ERRCRED / E002_TJNOVALD / others — clean message, raw fault only in logs+events
        raise HTTPException(status_code=502, detail={"code": e.code, "message": e.message})


@router.post("/search", response_model=schemas.FlightSearchResponse)
def search(body: schemas.FlightSearchRequest, db: Session = Depends(get_db), user=Depends(staff)):
    return _handle(lambda: FlightSearchService.search(db, body, user_id=getattr(user, "id", None)))


@router.post("/searches/{search_id}/fare-families")
def fare_families(search_id: str, offer_id: str = Query(...), db: Session = Depends(get_db), user=Depends(staff)):
    return _handle(lambda: FlightSearchService.fare_families(db, search_id, offer_id))


@router.get("/airports")
def airports(q: str = Query(..., min_length=2), db: Session = Depends(get_db), user=Depends(get_current_user)):
    return [{"iata": a.iata, "name": a.name, "country": a.country, "is_city": a.is_city}
            for a in AramixAirportCRUD.search(db, q)]


@router.post("/bookings", response_model=schemas.FlightBookingOut)
def create_booking(body: schemas.FlightBookingCreateRequest, db: Session = Depends(get_db), user=Depends(staff)):
    return _handle(lambda: FlightBookingService.create(db, body, user_id=getattr(user, "id", None)))


@router.post("/bookings/{booking_id}/mark-to-ticketing", response_model=schemas.FlightBookingOut)
def mark_to_ticketing(booking_id: str, body: schemas.MarkToTicketingRequest, db: Session = Depends(get_db), user=Depends(staff)):
    return _handle(lambda: FlightBookingService.mark_to_ticketing(db, booking_id, body.accept_amount_difference))


@router.post("/bookings/{booking_id}/ticketing", response_model=schemas.FlightBookingOut)
def ticketing(booking_id: str, db: Session = Depends(get_db), user=Depends(staff)):
    return _handle(lambda: FlightBookingService.ticketing(db, booking_id))


@router.post("/bookings/{booking_id}/update-price", response_model=schemas.FlightBookingOut)
def update_price(booking_id: str, body: schemas.UpdatePriceRequest, db: Session = Depends(get_db), user=Depends(staff)):
    return _handle(lambda: FlightBookingService.update_price(db, booking_id, accept=body.accept,
                                                             agency_net_amount=body.agency_net_amount))


@router.post("/bookings/{booking_id}/cancel", response_model=schemas.FlightBookingOut)
def cancel(booking_id: str, db: Session = Depends(get_db), user=Depends(require_admin)):
    return _handle(lambda: FlightBookingService.cancel(db, booking_id))


@router.post("/bookings/{booking_id}/cancel-tickets", response_model=schemas.FlightBookingOut)
def cancel_tickets(booking_id: str, db: Session = Depends(get_db), user=Depends(require_admin)):
    return _handle(lambda: FlightBookingService.cancel_tickets(db, booking_id))


@router.get("/bookings/{booking_id}", response_model=schemas.FlightBookingOut)
def get_booking(booking_id: str, db: Session = Depends(get_db), user=Depends(staff)):
    b = FlightBookingCRUD.get(db, booking_id)
    if not b:
        raise HTTPException(404, "Not found")
    return b
```

Register it in `app/app.py` (next to the MOT line):

```python
from .routers import mot
from .routers import flights            # <-- add
...
app.include_router(mot.router, tags=["Make Your Own Trip (MOT)"])
app.include_router(flights.router, tags=["Flights (Aramix)"])   # <-- add
```

New tables are auto‑created by the existing `Base.metadata.create_all(bind=engine)` in the lifespan. The only place you need an `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` is if you later add a column to an already‑deployed flights table.

---

## 9. Swap the MOT stub → real Aramix (keeps the frontend contract)

Today: `app/routers/mot.py` → `POST /api/v1/mot/public/flights/search` calls `search_servivuelo_flights(...)` in `app/integrations/servivuelo_client.py`, which returns hard‑coded dicts.

**Change `servivuelo_client.py`** to delegate to the real search while returning the *same dict shape the MOT frontend already renders*:

```python
import logging
from datetime import date
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)


async def search_servivuelo_flights(origin: str, destination: str, departure_date: date,
                                    return_date: Optional[date] = None,
                                    passengers: int = 1) -> List[Dict[str, Any]]:
    """Real Aramix AirAvailSearch, flattened to the MOT card shape.
    Falls back to an empty list on provider error (MOT price flow tolerates 0 flights)."""
    from ..db_config import SessionLocal
    from ..schemas import FlightSearchRequest, FlightSegmentIn, FlightPaxIn
    from ..flights_service import FlightSearchService
    from ..integrations.aramix import AramixError

    segments = [FlightSegmentIn(origin=origin, destination=destination, departure_date=departure_date)]
    if return_date:
        segments.append(FlightSegmentIn(origin=destination, destination=origin, departure_date=return_date))

    req = FlightSearchRequest(segments=segments, pax=FlightPaxIn(adults=passengers))
    db = SessionLocal()
    try:
        result = FlightSearchService.search(db, req)          # persists search + offers, returns rows
        cards = []
        for o in result["offers"]:
            cards.append({
                "flight_ref": o.id,                            # <-- MOT sends this back at checkout
                "search_id": result["search_id"],
                "provider": o.provider.value if hasattr(o.provider, "value") else str(o.provider),
                "airline": o.marketing_carrier,
                "origin": origin, "destination": destination,
                "cabin_class": (json_first(o.segments_json, "cabin_class") or "Economy"),
                "price_per_passenger": round((o.total_amount or 0) / max(passengers, 1), 2),
                "total_price": o.total_amount,
                "currency": o.currency,
                "baggage_included": json_first(o.baggage_json, "summary") or "See fare rules",
                "ticket_issue_date_limit": o.ticket_issue_date_limit.isoformat() if o.ticket_issue_date_limit else None,
            })
        return cards
    except AramixError as e:
        logger.warning("Aramix search failed (%s): %s", e.code, e.message)
        return []
    finally:
        db.close()


def json_first(blob, key):
    import json
    try:
        data = json.loads(blob or "[]")
        if isinstance(data, list) and data:
            return data[0].get(key)
        if isinstance(data, dict):
            return data.get(key)
    except Exception:
        pass
    return None
```

The MOT `/public/flights/search` response, `MOTCheckoutRequest.selected_flights`, `calculate_mot_breakdown` and the anti‑tampering check are **unchanged** — `total_price` still drives `flight_cost`.

**At MOT checkout** (`public_mot_checkout` in `mot.py`), after the `MOTBooking` row is committed, create the real flight booking and link it — additive, no contract change:

```python
    # after db.refresh(mot_booking)
    sel = req.selected_flights or {}
    if sel.get("flight_ref"):
        from ..flights_service import FlightBookingService
        from ..schemas import FlightBookingCreateRequest, FlightTravelerIn
        try:
            fb_req = FlightBookingCreateRequest(
                offer_id=sel["flight_ref"],
                mot_booking_id=mot_booking.id,
                trip_id=req.trip_id,
                travelers=[
                    FlightTravelerIn(
                        traveler_id=i + 1,
                        type="ADT",
                        first_name=p.first_name, last_name=p.last_name,
                        email=p.email, phone=p.phone,
                        document_number=p.passport_number,
                    ) for i, p in enumerate(req.passengers)
                ],
            )
            FlightBookingService.create(db, fb_req)     # DRAFT -> CREATED (or TICKETED if SAL auto-issue)
        except Exception as e:
            logger.warning("MOT flight booking deferred to ops: %s", e)
            # MOT booking already saved; ops can create/issue the flight from the admin Flights panel
```

Issue / cancel stay **admin‑initiated** via `POST /api/v1/flights/bookings/{id}/mark-to-ticketing` etc. — the public site never triggers ticketing or sees a credential.

---

## 10. Async tasks (nightly caches + LowCost reconciliation)

`app/workers/tasks.py` — add a class in the existing style:

```python
class FlightTasks:
    @staticmethod
    async def refresh_aramix_airports(ctx, *_):
        from ..db_config import SessionLocal
        from ..integrations.aramix import client as aramix
        from ..integrations.aramix import mappers
        from ..flights_crud import AramixAirportCRUD
        db = SessionLocal()
        try:
            rs = aramix.air_destination_airports_list()
            AramixAirportCRUD.upsert_many(db, mappers.airports_rs_to_list(rs))
            db.commit()
        finally:
            db.close()

    @staticmethod
    async def refresh_aramix_municipal_codes(ctx, *_):
        ...  # same shape, AirMunicipalCodeList -> AramixMunicipalCodeCRUD

    @staticmethod
    async def poll_pending_lowcost_bookings(ctx, *_):
        # find FlightBooking.state == PENDING (LCP), call AirBookingEdit, update state if resolved
        ...
```

`backend/workers/app/celery_app.py` — add beat entries next to the existing ones:

```python
    "refresh-aramix-airports": {
        "task": "tasks.refresh_aramix_airports",
        "schedule": crontab(hour=3, minute=15),
    },
    "refresh-aramix-municipal-codes": {
        "task": "tasks.refresh_aramix_municipal_codes",
        "schedule": crontab(hour=3, minute=30),
    },
    "poll-pending-lowcost-bookings": {
        "task": "tasks.poll_pending_lowcost_bookings",
        "schedule": 900.0,
    },
```

---

## 11. Admin Portal (`A-T-T`) — minimal surface

Follows the existing `src/lib/api.js` `request()` wrapper + a feature folder (like `src/features/my-trips`).

- `src/features/flights/api.js` — `flights.search`, `flights.fareFamilies`, `flights.createBooking`, `flights.markToTicketing`, `flights.ticketing`, `flights.updatePrice`, `flights.cancel`, `flights.cancelTickets`, `flights.get`, `flights.airports`, all `request("/flights/...", { method, body })`.
- `src/features/flights/store.js` — Zustand: `search → offers → selectedOffer → travelers → booking`.
- `src/features/flights/components/` — `FlightSearchForm`, `OfferList`, `FareFamiliesPicker`, `TravelerForm`, `BaggagePicker`, `BookingStatePanel` (shows `state`, an **Accept price change (+€X)** button that calls `markToTicketing({accept_amount_difference})`, ticket numbers, Cancel / Cancel tickets).
- `src/pages/FlightsPage.jsx` + a **"Flights" tab in `ManageTripPage`** (pass `trip_id` so the booking links to the priced trip).
- `src/App.jsx` — add `/flights` and `/manage-trip/:id/flights` routes inside `<ProtectedRoute>`.
- realtime: subscribe to `flight.booking.*` to refresh the panel live.

---

## 12. Test checklist (PDF §go-live)

1. `get_zeep().service.AirAvailSearch.__doc__` prints a real signature → WSDL reachable, creds loaded.
2. `AirDestinationAirportsList` populates `aramix_airports` (run the Celery task once).
3. Round‑trip `AirAvailSearch` (2 ADT + 1 INF, national, 1 stopover) → rows in `flight_searches` + `flight_offers`, `request_id` set.
4. `AirBookingCreate` on an Amadeus offer → `flight_bookings.state = CREATED`, `booking_reference` (locator) + `aramix_booking_id` persisted, `flight_booking_events` row.
5. `mark-to-ticketing` with **no** price change → `MARKED_TO_TICKETING`; with SAL payment form → `TICKETED` + per‑pax `ticket_number`.
6. Force `W001_DIFFEMB` → state `PRICE_CHANGED`, `amount_difference` set; repeat with `accept_amount_difference` → proceeds.
7. `AirBookingCancel` before issue → `CANCELLED`; `AirBookingCancelTickets` after issue → `TICKETS_CANCELLED`.
8. NDC offer: `PreCheckNDC` → `AirBookingCreate` (+`PreCheckNDCID`); immediate‑issue path yields tickets in the create response, deferred path needs `ticketing`.
9. LowCost: `PreCheckLowCostTf` → `CheckFeeLowCostTf` → `TicketingLowCostTf`; use Test `BookingStatusTravelfusion` = `Succeeded` / `Failed` / `Unconfirmed` to land `LCE` / `LCC` / `LCP`.
10. Issue against Saldo with the PDF test top‑up card (`PAN 4548812049400004`, `01/28`, CVV `123`, PIN `123456`); verify per‑pax price on the agency web; email locators to `Oliver.lopez@servivuelo.com`.
11. Request production credentials → change only `ARAMIX_ENV` / `ARAMIX_WSDL_URL` / `ARAMIX_SERVICE_URL` / creds in `.env`; re‑run Amadeus + NDC.

---

## 13. Build order (do it in this sequence)

1. `requirements.txt` + `.env` + `.env.example` + `config.py` (§1–2). `pip install zeep`.
2. `integrations/aramix/{constants,credentials,faults,client,__init__}.py` (§3a–3e). Verify WSDL loads (§12.1).
3. `mappers.py` skeleton (§3f) — fill `avail_rs_to_offers` + helpers from one saved Test envelope.
4. `models.py` flights block (§4). Boot the app once → `create_all` builds the 8 tables.
5. `schemas/flight_schemas.py` + `schemas/__init__.py` line (§5).
6. `flights_crud.py` (§6).
7. `flights_service.py` — `FlightSearchService` first, then `FlightBookingService.create`, then mark/ticket/cancel (§7).
8. `routers/flights.py` + register in `app.py` (§8). Exercise search → create → mark‑to‑ticketing on Test.
9. Swap `servivuelo_client.py` + MOT checkout link (§9).
10. `booking_rs_to_dict` traveler/segment helpers → run test checklist §12.4–12.7.
11. Fare Families, then NDC pre‑check, then LowCost pre‑check/check‑fee/ticketing + `poll_pending_lowcost_bookings` (§7, §10).
12. Residents fields on create + `AirMunicipalCodeList` cache.
13. Celery beat entries (§10).
14. Admin Portal feature folder (§11).
15. Full Test battery (§12) → request production creds → env‑only switch.

---

## 14. Guardrails (unchanged from the plan)

- Credentials only in `.env` → `config.py`/`os.getenv`; `credentials.build_credentials()` is the sole consumer; no flight endpoint or frontend build var carries them.
- No raw SOAP/XML in business columns — `mappers.py` is the only SOAP‑aware module; raw envelopes go to the logger / `raw_*_ref` pointers.
- Every inter‑call ID persisted: `request_id`, `pricing_group_id`, `pricing_group_option_id`, `itinerary_ids`, `aramix_booking_id`, `booking_reference`, `amount_difference`, `ticket_issue_date_limit`, `precheck_id`, `luggage_request_id`, `fare_families_request_id` + description, per‑pax `ticket_number`, `travelfusion_status`. `flight_booking_events` is a full audit trail.
- `E001`/`E002` → `AramixError` → HTTP 502 clean body. `W001_DIFFEMB` → `PRICE_CHANGED` state + explicit accept (auto only ≤ `ARAMIX_MAX_PRICE_DIFF`). LowCost `LCP` → `PENDING` + "do not rebook" + reconciliation poll.
- Test environment first; production is an env‑only switch.
- Additive only: new package, 8 new tables, new schemas/crud/service/router modules, one MOT wiring change. `trips` / `trip_packages` / `bookings` / `payments` and all other services untouched.
- No undocumented Aramix fields — every method/object/ID/status above is from `wcfMotorPublicoAramix_Integracion.pdf` / `ndoc.aramix.es`.
