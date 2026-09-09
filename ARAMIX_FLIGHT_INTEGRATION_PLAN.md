# Aramix Flight API — Implementation Plan

**Status:** Plan only. No code has been changed.
**Source of truth:** `wcfMotorPublicoAramix_Integracion.pdf` (Servivuelo/Aramix "WCF Público: Integración Web Services", v1.0 2020, rev. 2023).
**Scope:** Backend SOAP/WCF integration + minimal, architecture-aligned surfacing in the Admin Portal, with an optional Phase 2 for the public trip site.

---

## 1. What the three applications are

| Repo | Role | Stack | How it talks to the backend |
|---|---|---|---|
| `artchitectours-grid-journey` | **Trip site** — public booking site (trips that have a price) | React 19, TanStack Start/Router/Query, Tailwind v4, shadcn, Stripe Elements | `src/lib/api.ts` — TanStack `createServerFn` server functions → `http://localhost:8000/we-travel/api/v1/public/...` |
| `A-T-T` | **Admin portal** — CRM/ops backoffice | React 18, Vite 5, React Router v6, Zustand, plain JSX, axios/fetch | `src/lib/api.js` — `request()` fetch wrapper with bearer token from `localStorage` → `http://localhost:8000/we-travel/api/v1/...` |
| `https-artchitectourstravel.com-...` (this repo) | **Backend** — Python 3 / FastAPI monorepo | FastAPI, SQLAlchemy 2, Pydantic v2, Postgres, Redis, Celery | `main.py` mounts sub-apps; the active one is **`we_travel_service`** at `/we-travel` |

### Backend anatomy (the part we extend)

`backend/we_travel_service/` is the newest, most actively developed service and already owns Trips, TripPackages (price/currency/deposit/installments), Bookings, Participants, Payments, Refunds, Discounts, plus Stripe/PayPal integrations. Its conventions:

- **Config:** `app/config.py` — `Settings(BaseSettings)` (pydantic-settings), loads `.env` from repo root. All secrets live here, read from env.
- **Integrations:** `app/integrations/<provider>.py` — a client class (`StripeClient`, `PayPalClient`) with static/class methods, **lazy imports of the SDK**, credentials read from `settings`, structured logging, never leaks raw provider payloads upward.
- **Models:** `app/models.py` — SQLAlchemy, `Base.metadata.schema = "we_travel"`, string-UUID PKs via `generate_uuid()`, `str, enum.Enum` enums.
- **Schemas:** `app/schemas.py` — Pydantic v2 (`model_dump`, `model_config`).
- **CRUD:** `app/crud.py` — `XxxCRUD` classes, static methods, pure persistence.
- **Services:** `app/services.py` — `XxxService` classes: business logic orchestrating CRUD + integrations + realtime events.
- **Routers:** `app/routers/v1/*.py` — thin `APIRouter()`s; deps `get_db`, `get_current_user`, `require_admin`, `require_roles(...)`; registered in `app/app.py`. Public (unauthenticated) routes live in `app/routers/v1/public_*.py` under `/we-travel/api/v1/public/*`.
- **Realtime mesh:** `enqueue_and_broadcast(db, event_type, data)` (called right after `db.commit()`) pushes an SSE event to this service's own frontends and fans the event out to the other services. This is how the Admin Portal and Trip site get live updates.
- **Migrations:** idempotent `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` blocks in `app/app.py`'s `lifespan` (mirrored in root `main.py` lifespan), then `Base.metadata.create_all(bind=engine)`. Brand-new tables are picked up by `create_all` automatically.
- **Async jobs:** Celery — `backend/workers/app/celery_app.py` (beat schedule) + `backend/we_travel_service/app/workers/tasks.py`.
- **No SOAP library today.** `requirements.txt` has `httpx` and `requests` but no `zeep`.

---

## 2. What the Aramix document actually specifies

### 2.1 Environments & transport

- Protocol: **SOAP / WCF**.
- **Test:** service `http://integrawspublico.aramix.es/v1_0/ServiceAereo.svc`, WSDL `…/ServiceAereo.svc?singleWsdl`.
- **Production:** `https://wspublico.aramix.es/v1_0/ServiceAereo.svc` (+ `?singleWsdl`).
- Full object/method reference: `http://ndoc.aramix.es`.
- Start on **Test**. Test is wired to the real provider and can be unstable.

### 2.2 Authentication

Every web method's **first parameter** is `AuthenticationCredentials { AgencyID, Password, UserID }`. These three values are the only credentials and must stay server-side.

### 2.3 Search methods (input `AirAvailRQ`, output `AirAvailRS`)

- `AirAvailSearch` — origin/destination, 1 itinerary (one-way) or 2 (round-trip).
- `AirAvailCalendarSearch` — cheapest combos around a date (`AirCalendarCombinations`).
- `AirAvailMultiSegmentSearch` — 1–6 O&D segments (multi-city).
- `AirAvailGetRateNotes` — fare notes for a search result.
- `AirDestinationAirportsList` — active airports (incl. Renfe stations). **Cache locally, refresh nightly** — do not call repeatedly.
- `AirMunicipalCodeList` — municipality codes for resident bookings.

`AirAvailRQ` essentials: `FlightSegments` (1 seg one-way / 2 segs round-trip / up to 6 multi), `Travelers` (each `AirTravelerInfo` with `TravelerType` Adult/Child/Infant and a `TravelerID` 1..n; ≥1 adult; adults ≥ infants). Toggles: `IncludeLowCost` (bool), `IncludeNDC` (`SinNDC` default / `ConNDC` / `SoloNDC`).

`AirAvailRS`: check `Error` first. Then `AirAvail` holds:
- `AirItineraries[]` — `AirItinerary` (id, segment number, origin/destination, dep/arr datetime, `AirItineraryLegs[]` with technical stops, total duration). No prices.
- `AirPricingGroups[]` — `AirPricingGroup` (`PricingGroupID`, per-pax ticket/tax/fee amounts, `AirFareNotes`, ticketing deadline, `AirPricingGroupOptions[]`).
  - `AirPricingGroupOption` — `PricingGroupOptionID`, `PricingGroupID`, `MarketingCarrierCode`, `AirPricedItineraries[]` (each with `ItineraryID` cross-referencing `AirItineraries`, `AirPricedItineraryLegs[]` with `FareCode`, `FareType`, `CabinClass`, `CabinType`, `AvailableSeats`, baggage in pieces or weight), plus flags `IsFareFamilies`, `MandatoryTSAData`, `TransitUSA`.
- `RequestID` — unique id of the search call. **Required for booking.**
- For resident O&Ds: `IsResidentDestination=true`, `AirMunicipalCodes[]`, `AirResidentDocumentTypes[]`.

### 2.4 Regular (Amadeus) booking lifecycle

1. **`AirBookingCreate`** — inputs: search `RequestID`, `PricingGroupID`, the `ItineraryID`s to book, traveler data, payment form. Output `AirBookingRS { AirBooking, Error, RequestID }`. `AirBooking` carries `BookingReference` (locator/PNR), booking id, segments/legs, travelers, amounts (`TotalAmount`, `TotalAgencyAmount`), `TicketIssueDateLimit`, tickets (once issued).
2. **`AirBookingMarkToTicketing`** — input `AirBookingMarkToTicketingRQ` (booking id, `AmountDifference`). Re-prices the booking:
   - **No price change** → booking becomes *ready to issue*.
   - **Price changed** → `AirBookingRS.Warnings` contains **`W001_DIFFEMB`** and `AirBookingRS.AmountDifference` holds the delta. Nothing is marked. To proceed, **call again** with `AirBookingMarkToTicketingRQ.AmountDifference` set to the returned delta (Step 2 of the handshake).
   - When payment form = **Saldo (SAL / prepaid balance)** and provider = Amadeus, tickets **auto-issue** on mark — `AirBookingTicketing` is *not* called for Amadeus.
3. **`AirBookingTicketing`** — **only for NDC** (and the LowCost variant). Prepaid-balance issue only. Re-prices; a price increase over `AmountDifference` aborts with an error.
4. **`AirBookingCancel`** — cancels a booking. **Not allowed once tickets are issued** — cancel tickets first.
5. **`AirBookingCancelTickets`** — voids tickets (only if issued); also cancels the booking; refuses if the airline would charge a penalty.

Supporting methods: `AirBookingEdit` (fetch a booking), `AirBookingGetRateNotes`, `AirBookingSearch` (paged, `RecordCount`), `AirBookingUpdateTravelerTSAData`, `AirBookingImport`, `AirBookingGetPaxFares` / `AirBookingChangePaxFares`.

**`AirBookingUpdatePrice`** (Amadeus, price drift between booking day and ticketing):
- 1st call: `credentials` + `IdAereoReserva`. Price **drop** → applied automatically, new amounts returned. Price **rise** → returns `DiferencialRealExistente` and waits.
- 2nd call: `credentials` + `IdAereoReserva` + `DiferencialPermitido` (= `DiferencialRealExistente`) + `ImporteNetoAgencia`. Confirms and updates.

### 2.5 Resident bookings

Same `AirAvailSearch` (no resident flag sent, no discount shown). If `IsResidentDestination=true`, `AirBookingCreate` sends per-traveler `IsResident`, `IsResidentValidate`, `ResidentDocumentType`, `ResidentCityCode`. Discount is applied at booking; residence is verified against **SARA** at issue time. Municipality codes come from `AirMunicipalCodeList` / the search response.

### 2.6 LowCost (Travelfusion) — different methods, immediate issue, no cancel

1. `AirAvailSearch` with `IncludeLowCost=true` (LowCost tariffs flagged in the pricing scheme; **no multi-city, no calendar**).
2. **`AirBookingPreCheckLowCostTf`** — input `AirBookingPreCheckTfLowCostRQ`. Returns baggage options (`OutwardLuggageOptions`/`ReturnLuggageOptions` or `LuggageOptions`, `AdvancedAncillaryOptions`) and re-checks price (Travelfusion price cache may be stale). Returns a `LuggageRequestID` / `RequestID`.
3. **`AirBookingCheckFeeLowCostTf`** — input is the same `AirBookingRQ` as `AirBookingCreate`. Required per pax: `TravelerType`, `TravelerTitle`, `DocumentType`, `FirstName`, `LastName`, `DocumentNumber`, `Email`, `BirthDate`, `Phone` (phone format `Type|IntlCode|AreaCode|Number|Ext`, not required for infants). Selected baggage goes in `LstBaggageLowCostTf` (`AirBookingBaggageLowCostTf { NumberOption, LuggageOption }`); Ryanair cabin bag in `CabinBaggageTravelfusion`. Must pass the `LuggageRequestID`. Test-only: `BookingStatusTravelfusion` = `Succeeded` (LCE) / `Failed` (LCC) / `Unconfirmed` (LCP).
4. **`AirBookingTicketingLowCostTf`** — input `AirBookingTicketingRQ` with `LowCostPreReserveID` = the pre-check `RequestID`. Success → status **LCE**; payment/provider failure → **LCC** (restart the whole flow); no timely provider response → **LCP** *pending* (tickets may already be charged — tell the user **not to rebook**; Servivuelo operators reconcile it).

Payment form is always Saldo. **Cancellations are not implemented by Servivuelo** for LowCost.

### 2.7 NDC (currently Iberia only) — pre-check, immediate or deferred issue

1. `AirAvailSearch` with `IncludeNDC` = `ConNDC` or `SoloNDC` (**no multi-city, no calendar**).
2. **`AirBookingPreCheckNDC`** — input `AirBookingPreCheckNDCRQ`. Re-checks price, flags baggage discrepancy vs. availability, returns contractable extra-baggage services (`AirBookingBaggageNDC`) and prices, and **says whether the booking will be immediate-issue or deferred**. Returns a `RequestID`.
3. **`AirBookingCreate`** — same object as Amadeus, plus `PreCheckNDCID` = the pre-check `RequestID`. Extra baggage per pax via `LstBaggageNDC` (`AirBookingBaggageNDC` with `CantidadAReservar`). If the booking is **immediate-issue** (or SAL payment form), tickets are issued in this call and the response carries ticket numbers. If **deferred**, only the booking is created.
4. **`AirBookingTicketing`** — deferred issue, prepaid balance only, allowed only before `AirBooking.TicketIssueDateLimit`.
5. **`AirBookingCancelTickets`** — 24h penalty-free void; **also cancels the booking**; refund arrives in two parts (tickets, then ancillaries). Non-issued NDC bookings can still use `AirBookingCancel`.

### 2.8 Fare Families (Amadeus)

1. `AirAvailSearch` (`IncludeLowCost=false`, no `IncludeNDC`).
2. **`AirAvailGetFareFamilies`** — only when the chosen `AirPricingGroupOption.IsFareFamilies=true`. Returns `AirAvailFareFamiliesRS { RequestID, AvailRequestID, PricingGroupID, ItinerariesID[], FareFamiliesOptions[] }`; each option has per-segment/per-leg `Name` + `Description` + `Services[]` + `CurrencyPrices { TotalAmount, TotalAgencyAmount, AmountDifferenceAvail }`.
3. **`AirBookingCreate`** with `FareFamiliesBooking=true`, `FareFamiliesRequestID` = option `RequestID`, `FareFamiliesDescription[]` = the selected option's `Description` string list.

### 2.9 Errors & Warnings

| Type | Code | Meaning |
|---|---|---|
| Error | `E001_ERRCRED` | Invalid credentials / permissions |
| Error | `E002_TJNOVALD` | Agency payment card invalid / missing |
| Warning | `W001_DIFFEMB` | Re-pricing differs from original by `AmountDifference` |

Every response object exposes `Error` (null = OK) and, for bookings, `Warnings[]`.

### 2.10 IDs that must be persisted between calls

`RequestID` (search) · `PricingGroupID` · `PricingGroupOptionID` · `ItineraryID` (+ `AirItineraryLegID`) · `BookingID` / `IdAereoReserva` · `BookingReference` (locator/PNR) · `AmountDifference` · `TicketIssueDateLimit` · `LuggageRequestID` / `LowCostPreReserveID` (LowCost) · `PreCheckNDCID` (NDC) · `FareFamiliesRequestID` + `FareFamiliesDescription[]` · per-pax ticket numbers · Travelfusion status code (LCE/LCC/LCP).

### 2.11 Go-live path (from the PDF)

Run the documented test battery (round-trips: 2ADT+1INF national w/ 1 stopover; 1ADT+1INF European w/ 1 stopover; 1ADT+1CHD to USA; residents combo; 3-segment multi-city; LowCost FR/FR+SpeedyBoard/U2; NDC set), issue against Saldo using the provided top-up test card (`PAN 4548812049400004`, exp `01/28`, CVV `123`, PIN `123456`), verify each booking on the agency web with matching per-pax price, email the locators to `Oliver.lopez@servivuelo.com`, then request production credentials and repeat (Amadeus + NDC only) in production.

---

## 3. Integration flow as it maps onto this codebase

```
                         ┌─────────────────────────── Admin Portal (A-T-T) ────────────────────────────┐
                         │  ManageTripPage → "Flights" tab  /  FlightsPage                             │
                         │  search → pick offer → (fare families) → create → mark-to-ticket → ticket   │
                         │  → cancel / cancel-tickets → view state + ticket numbers                    │
                         └───────────────┬───────────────────────────────────────────────┬────────────┘
                                         │  bearer JWT (require_admin / require_roles)    │  SSE live updates
                                         ▼                                               │
   Trip site (Phase 2, optional) ──────► FastAPI  we_travel_service  /we-travel/api/v1   │
   public flight search + add-to-trip    routers/v1/flights.py  +  public_flights.py     │
                                         │                                               │
                                         ▼                                               │
                              flights_service.py  (FlightSearchService,                  │
                              FlightBookingService — state machine, provider branching,  │
                              W001 handshake, price-change handling)                     │
                                    │                    │                    │          │
                                    ▼                    ▼                    ▼          │
                         flights_crud.py        integrations/aramix/     realtime:       │
                         (persist every ID,      client.py (zeep SOAP)   enqueue_and_ ───┘
                         audit every call)       mappers.py (SOAP↔DTO)   broadcast(...)
                                    │            credentials.py, faults.py, constants.py
                                    ▼
                         Postgres  schema "we_travel"  (8 new tables, nothing existing touched)
                                                        │
                                                        ▼
                              Aramix WCF  —  TEST: http://integrawspublico.aramix.es/v1_0/ServiceAereo.svc?singleWsdl
```

**Provider branching inside `FlightBookingService`:**

| Provider | Create path | Issue path | Cancel |
|---|---|---|---|
| **Amadeus (regular)** | `AirBookingCreate` | `AirBookingMarkToTicketing` (2-step on `W001`); auto-issues when SAL | `AirBookingCancel` (pre-ticket) / `AirBookingCancelTickets` |
| **Amadeus + Fare Families** | `AirAvailGetFareFamilies` → `AirBookingCreate` (+ FF fields) | same as Amadeus | same as Amadeus |
| **NDC** | `AirBookingPreCheckNDC` → `AirBookingCreate` (+ `PreCheckNDCID`) — may auto-issue | `AirBookingTicketing` (deferred, before `TicketIssueDateLimit`) | `AirBookingCancel` (pre-ticket) / `AirBookingCancelTickets` (also cancels booking) |
| **LowCost (Travelfusion)** | `AirBookingPreCheckLowCostTf` → `AirBookingCheckFeeLowCostTf` | `AirBookingTicketingLowCostTf` (+ `LowCostPreReserveID`) → LCE / LCC / LCP | not supported |
| **Residents** | `AirBookingCreate` (+ per-pax resident fields) | SARA verified at issue | as per underlying provider |

**Booking state machine (`flight_bookings.state`):**

```
DRAFT ──AirBookingCreate──► CREATED
CREATED ──MarkToTicketing (no diff)──► MARKED_TO_TICKETING ──(SAL auto)──► TICKETED
CREATED ──MarkToTicketing (W001_DIFFEMB)──► PRICE_CHANGED ──retry w/ AmountDifference──► MARKED_TO_TICKETING
CREATED (NDC immediate) ─────────────────────────────────────────────────► TICKETED
CREATED (NDC deferred) ──AirBookingTicketing──► TICKETED
CREATED (LowCost) ──AirBookingTicketingLowCostTf──► TICKETED (LCE) | CANCELLED (LCC) | PENDING (LCP)
CREATED | MARKED_TO_TICKETING ──AirBookingCancel──► CANCELLED
TICKETED ──AirBookingCancelTickets──► TICKETS_CANCELLED (+ booking cancelled)
any ──Aramix .Error──► FAILED (previous state retained in audit)
```

**Error / warning rules (implemented once, in the service layer):**

- Check `response.Error` first on every call → raise `AramixError` (map `E001_ERRCRED`, `E002_TJNOVALD`) → API responds `502` with a clean message; the raw fault is logged + stored in `flight_booking_events`, never returned.
- `W001_DIFFEMB` in `Warnings` → **not** an error. Persist `amount_difference`, set state `PRICE_CHANGED`, return the delta to the caller. Re-issue only after an explicit "accept price change" call (or automatically only when `delta <= ARAMIX_MAX_PRICE_DIFF`, default `0`).
- `AirBookingUpdatePrice`: price drop → apply + persist new amounts; price rise → return `DiferencialRealExistente`, require the 2nd call with `DiferencialPermitido` + `ImporteNetoAgencia`.
- LowCost `LCP` → state `PENDING`, schedule a reconciliation poll task, surface "do not rebook — under review".
- Nothing that changes money is auto-accepted without an explicit admin action above the configured threshold.

---

## 4. Clean application-level model (new Postgres tables, `we_travel` schema)

No raw SOAP/XML is ever persisted in a business column — envelopes go to a log/`raw_*_ref` only. All PKs are string UUIDs, matching `generate_uuid()`.

| Table | Purpose / key columns |
|---|---|
| `flight_searches` | one row per `AirAvailSearch*` call. `request_id` (Aramix `RequestID`), `search_type` (oneway/return/multi/calendar), `origin`/`destination`/`segments_json`, `pax_json`, `include_lowcost`, `include_ndc`, `trip_id` (nullable FK → `trips.id`), `created_by`, `created_at`, `expires_at` |
| `flight_offers` | one row per `AirPricingGroupOption` worth showing. `search_id` FK, `pricing_group_id`, `pricing_group_option_id`, `itinerary_ids_json`, `marketing_carrier`, `fare_type`, `provider` (amadeus/ndc/lowcost), `is_fare_families`, `is_resident_destination`, `mandatory_tsa`, `transit_usa`, `total_amount`, `total_agency_amount`, `currency`, `taxes_json`, `baggage_json`, `ticket_issue_date_limit`, `segments_json` (clean, human-readable), `created_at` |
| `flight_bookings` | the aggregate. `offer_id` FK, `search_id`, `aramix_booking_id`, `booking_reference` (locator), `provider`, `state` (enum above), `travelfusion_status` (LCE/LCC/LCP), `amount_total`, `amount_agency`, `currency`, `amount_difference`, `payment_form` (SAL/card), `precheck_id` (NDC `PreCheckNDCID` / LowCost `LowCostPreReserveID`), `luggage_request_id`, `fare_families_request_id`, `fare_families_description_json`, `ticket_issue_date_limit`, `is_resident`, `trip_id` (nullable FK → `trips.id`), `we_travel_booking_id` (nullable FK → `bookings.id`), `created_by`, `created_at`, `updated_at` |
| `flight_travelers` | `flight_booking_id` FK, `traveler_id` (1..n), `type`, `title`, `first_name`, `last_name`, `document_type`, `document_number`, `birth_date`, `email`, `phone`, `is_resident`, `resident_document_type`, `resident_city_code`, `tsa_data_json`, `baggage_selection_json`, `ticket_number`, `ticket_amount`, `tax_amount`, `fee_amount` |
| `flight_segments` | `flight_booking_id` FK, `segment_number`, `origin`, `destination`, `departure_dt`, `arrival_dt`, `marketing_carrier`, `operating_carrier`, `flight_number`, `cabin_class`, `cabin_type`, `fare_code`, `legs_json` (incl. technical stops) |
| `flight_booking_events` | audit trail — one row per Aramix call. `flight_booking_id` FK (nullable for search), `method` (`AirBookingCreate`…), `request_id`, `direction`, `warnings_json`, `error_code`, `error_message`, `raw_request_ref`, `raw_response_ref`, `created_at` |
| `aramix_airports` | local cache of `AirDestinationAirportsList`. `iata` PK, `name`, `is_city`, `country`, `active`, `updated_at`. Refreshed nightly by Celery beat |
| `aramix_municipal_codes` | local cache of `AirMunicipalCodeList`. `code` PK, `name`, `iata`, `updated_at` |

**Relationship to "a trip that has a price":** `flight_bookings.trip_id` and `flight_bookings.we_travel_booking_id` are *nullable* links. Land pricing stays entirely in `trip_packages.price`; a flight is shown/rolled up as a **separate line item / supplier cost** against the trip or its `bookings` row. The existing `trips`, `trip_packages`, `bookings`, `payments` tables and models are **not modified**.

---

## 5. Configuration (env vars only — never sent to any frontend)

Add to `backend/we_travel_service/app/config.py` `Settings` and to `.env` (real values) + a new `.env.example` entry (placeholders):

```
ARAMIX_ENV=test
ARAMIX_WSDL_URL=http://integrawspublico.aramix.es/v1_0/ServiceAereo.svc?singleWsdl
ARAMIX_SERVICE_URL=http://integrawspublico.aramix.es/v1_0/ServiceAereo.svc
ARAMIX_AGENCY_ID=            # from Servivuelo
ARAMIX_USER_ID=              # from Servivuelo
ARAMIX_PASSWORD=             # from Servivuelo
ARAMIX_PAYMENT_FORM=SAL      # Saldo / prepaid balance (auto-issue for Amadeus & NDC)
ARAMIX_MAX_PRICE_DIFF=0      # auto-accept W001 delta up to this; else require explicit accept
ARAMIX_TIMEOUT_SECONDS=45
ARAMIX_SOAP_LOG=true         # log raw envelopes to file/logger, not to business tables
```

`config.py` never hardcodes a fallback for the three credential vars — missing → startup error (matches the `db_config.py` precedent).

---

## 6. Files to create / change

### Backend — CREATE

| Path | Contents |
|---|---|
| `backend/we_travel_service/app/integrations/aramix/__init__.py` | package marker + `get_client()` accessor |
| `backend/we_travel_service/app/integrations/aramix/client.py` | `AramixClient` — builds a `zeep` client from `ARAMIX_WSDL_URL` (cached WSDL), one thin method per web method (`air_avail_search`, `air_avail_calendar_search`, `air_avail_multi_segment_search`, `air_avail_get_rate_notes`, `air_destination_airports_list`, `air_municipal_code_list`, `air_avail_get_fare_families`, `air_booking_create`, `air_booking_edit`, `air_booking_mark_to_ticketing`, `air_booking_ticketing`, `air_booking_cancel`, `air_booking_cancel_tickets`, `air_booking_update_price`, `air_booking_precheck_ndc`, `air_booking_precheck_lowcost_tf`, `air_booking_check_fee_lowcost_tf`, `air_booking_ticketing_lowcost_tf`, `air_booking_search`, `air_booking_update_traveler_tsa_data`), each injecting `AuthenticationCredentials`, applying timeout + one retry on transport error, and emitting the raw envelope to the logger. Lazy `import zeep`. |
| `backend/we_travel_service/app/integrations/aramix/credentials.py` | `build_credentials()` → dict/zeep type from `settings` |
| `backend/we_travel_service/app/integrations/aramix/faults.py` | `AramixError`, `AramixWarning`; `raise_for_error(response)`, `collect_warnings(response)`; code map for `E001_ERRCRED` / `E002_TJNOVALD` / `W001_DIFFEMB` |
| `backend/we_travel_service/app/integrations/aramix/mappers.py` | pure functions SOAP object ↔ clean DTO (`AirAvailRS` → `list[FlightOfferDTO]`, `AirBookingRS` → `FlightBookingDTO`, DTO → `AirBookingRQ`). **The only place SOAP shapes are touched.** |
| `backend/we_travel_service/app/integrations/aramix/constants.py` | enums: `FlightProvider`, `FlightBookingState`, `TravelfusionStatus` (LCE/LCC/LCP), `IncludeNDC` (SinNDC/ConNDC/SoloNDC), warning/error codes, `AMADEUS_STATE_BEM` |
| `backend/we_travel_service/app/flights_crud.py` | `FlightSearchCRUD`, `FlightOfferCRUD`, `FlightBookingCRUD`, `FlightTravelerCRUD`, `FlightBookingEventCRUD`, `AramixAirportCRUD`, `AramixMunicipalCodeCRUD` — static-method style, matches `crud.py` |
| `backend/we_travel_service/app/flights_service.py` | `FlightSearchService` (search + fare families + local-airport lookups), `FlightBookingService` (create/precheck/mark-to-ticket/ticket/update-price/cancel/cancel-tickets, state machine, provider branching, `W001` handshake, price-change resolution, `enqueue_and_broadcast` after each commit) |
| `backend/we_travel_service/app/routers/v1/flights.py` | authenticated router (`require_admin` / `require_roles("manager","staff")`) |
| `backend/we_travel_service/app/routers/v1/public_flights.py` | unauthenticated **search/offer read only** for the trip site (Phase 2); no create/ticket here |
| `backend/we_travel_service/tests/test_aramix_client.py`, `.../test_flights_service.py` | mock the SOAP client, assert ID persistence, `W001` two-step, state transitions, provider branching, error mapping |

### Backend — MODIFY

| Path | Change |
|---|---|
| `backend/we_travel_service/app/models.py` | append a clearly-bannered "FLIGHTS (Aramix)" section with the 8 tables from §4 |
| `backend/we_travel_service/app/schemas.py` | append flight/offer/booking/traveler request+response Pydantic v2 schemas |
| `backend/we_travel_service/app/config.py` | add the `ARAMIX_*` settings from §5 |
| `backend/we_travel_service/app/app.py` | `include_router(flights.router, prefix="/api/v1/flights", tags=["Flights"])` + `public_flights` under `/api/v1/public/flights`; new models are auto-created by the existing `Base.metadata.create_all` |
| `backend/we_travel_service/app/workers/tasks.py` | `refresh_aramix_airports()` + `refresh_aramix_municipal_codes()` (nightly), `poll_pending_lowcost_bookings()` |
| `backend/workers/app/celery_app.py` | add beat entries for the two nightly refresh tasks |
| `requirements.txt` | add `zeep==4.2.1` (SOAP/WSDL; pulls `lxml`; `requests` already present) |
| `.env` | add `ARAMIX_*` (real Test credentials) |
| `.env.example` *(create if absent)* | add `ARAMIX_*` placeholders |
| `main.py` | *(optional, only to honor the repo's mirrored-bootstrap convention)* mirror new-table creation in root lifespan — not required functionally |
| `docker-compose.yml` | no change expected (worker already runs; env comes from `.env`) |

### Admin Portal (`A-T-T`) — CREATE / MODIFY

| Path | Change |
|---|---|
| `src/features/flights/api.js` *(create)* | wraps the shared `request()` from `src/lib/api.js` with a `flights.*` namespace (`search`, `fareFamilies`, `createBooking`, `markToTicketing`, `ticketing`, `updatePrice`, `cancel`, `cancelTickets`, `list`, `get`, `airports`) |
| `src/features/flights/store.js` *(create)* | Zustand store for the search → offer → booking wizard state |
| `src/features/flights/components/*` *(create)* | `FlightSearchForm`, `OfferList`, `FareFamiliesPicker`, `TravelerForm`, `BaggagePicker`, `BookingStatePanel` (state, `AmountDifference` accept, ticket numbers, cancel) |
| `src/pages/FlightsPage.jsx` *(create)* | standalone page, and/or a **"Flights" tab inside `ManageTripPage`** so a flight can be attached to a priced trip |
| `src/App.jsx` *(modify)* | register `/flights` and/or `/manage-trip/:id/flights` route |
| `src/lib/realtime.js` *(modify, if needed)* | subscribe to `flight.booking.*` events for live state updates |

### Trip site (`artchitectours-grid-journey`) — Phase 2, optional

| Path | Change |
|---|---|
| `src/lib/flights.ts` *(create)* | `createServerFn` wrappers for `public/flights/search` + `public/flights/offers/{id}` |
| a flights section in `src/routes/book.$slug.tsx` *(modify)* | reuse the existing add-on/step pattern to let a customer attach a flight offer to a priced trip; the actual ticket issue still happens admin-side |

### Not touched (explicit)

`trips` / `trip_packages` / `bookings` / `payments` tables and models · existing Stripe/PayPal integration & payment services · `tours_service` · `trip-service` · `catalogue`/`crm`/`operations` services · admin CRM/library/content pages.

---

## 7. Backend API surface (new)

**Public (Phase 2, unauthenticated, server holds credentials):**
- `POST /we-travel/api/v1/public/flights/search`
- `GET  /we-travel/api/v1/public/flights/offers/{search_id}`

**Authenticated (`require_admin` / `require_roles`):**
- `POST /we-travel/api/v1/flights/search`
- `POST /we-travel/api/v1/flights/searches/{id}/fare-families` *(Amadeus, when `is_fare_families`)*
- `GET  /we-travel/api/v1/flights/airports` · `POST /we-travel/api/v1/flights/airports/refresh`
- `POST /we-travel/api/v1/flights/bookings` — body `{ offer_id, travelers[], payment_form?, options{ residents?, fare_families?, baggage? }, trip_id? }` → runs `AirBookingPreCheckNDC` / LowCost pre-check + check-fee as needed, then `AirBookingCreate`
- `POST /we-travel/api/v1/flights/bookings/{id}/mark-to-ticketing` — body `{ accept_amount_difference?: number }` (handles the `W001_DIFFEMB` two-step)
- `POST /we-travel/api/v1/flights/bookings/{id}/ticketing` *(NDC deferred / LowCost)*
- `POST /we-travel/api/v1/flights/bookings/{id}/update-price` — body `{ accept?: boolean, agency_net_amount?: number }` (Amadeus 2-call handshake)
- `POST /we-travel/api/v1/flights/bookings/{id}/cancel`
- `POST /we-travel/api/v1/flights/bookings/{id}/cancel-tickets`
- `GET  /we-travel/api/v1/flights/bookings` · `GET /we-travel/api/v1/flights/bookings/{id}` (local DB; `?refresh=true` calls `AirBookingEdit`)

Every mutating call: persist all returned IDs (§2.10) to `flight_bookings` / `flight_travelers` / `flight_segments`, write a `flight_booking_events` row, then `enqueue_and_broadcast("flight.booking.<action>", payload)`.

---

## 8. Implementation order (step by step)

1. **Deps & config** — add `zeep` to `requirements.txt`; add `ARAMIX_*` to `config.py`, `.env`, `.env.example`. Confirm the Test WSDL loads (`zeep` can parse `?singleWsdl`).
2. **SOAP client** — `integrations/aramix/{client,credentials,faults,constants}.py`. Smoke-test `AirDestinationAirportsList` and one `AirAvailSearch` against Test with real credentials.
3. **Models & schemas** — 8 tables in `models.py`; DTOs + request/response schemas in `schemas.py`. Start the app once so `create_all` builds the tables.
4. **Mappers** — `mappers.py`: `AirAvailRS` → offers, `AirBookingRS` → booking/travelers/segments, DTO → `AirBookingRQ`. Unit-test with saved sample envelopes.
5. **CRUD** — `flights_crud.py`.
6. **Search service + routers** — `FlightSearchService`, `flights.py` search/offers/airports, `public_flights.py`. Nightly airport/municipal cache tasks + beat entries.
7. **Amadeus booking** — `FlightBookingService`: `AirBookingCreate` → `AirBookingMarkToTicketing` (incl. `W001` two-step) → SAL auto-issue → `AirBookingCancel` / `AirBookingCancelTickets`. Wire realtime events. Add `AirBookingUpdatePrice` (both calls).
8. **Fare Families** — `AirAvailGetFareFamilies` + `AirBookingCreate` FF fields.
9. **NDC** — `AirBookingPreCheckNDC` → `AirBookingCreate` (`PreCheckNDCID`, immediate vs deferred) → `AirBookingTicketing` → `AirBookingCancelTickets`.
10. **LowCost** — `AirBookingPreCheckLowCostTf` → `AirBookingCheckFeeLowCostTf` → `AirBookingTicketingLowCostTf`; LCE/LCC/LCP handling + `poll_pending_lowcost_bookings`. Use `BookingStatusTravelfusion` to exercise all three in Test.
11. **Residents** — resident fields on create; surface `AirMunicipalCodeList` cache; SARA outcome reflected in state.
12. **Admin Portal UI** — `src/features/flights/*`, `FlightsPage.jsx` + `ManageTripPage` "Flights" tab, route in `App.jsx`, realtime subscription.
13. **Trip-link roll-up** — show flight cost as a line item against the trip / `we_travel` booking (no schema change to existing tables).
14. **Test battery** — run the §2.11 list on Test, issue against Saldo with the test top-up card, verify per-pax prices on the agency web, email locators to `Oliver.lopez@servivuelo.com`.
15. **Production** — obtain prod credentials, flip `ARAMIX_ENV`/URLs via env only, re-run Amadeus + NDC battery.
16. *(Optional)* **Trip site Phase 2** — public search + attach-flight step in `book.$slug.tsx`.

---

## 9. Guardrails honored

- Credentials: only in `.env` → `config.py`; the SOAP client is the sole consumer; no flight endpoint returns them; no frontend build var carries them.
- No raw SOAP/XML crosses the service boundary — `mappers.py` converts to DTOs; raw envelopes go to logs / `raw_*_ref` only.
- Every inter-call ID from §2.10 is persisted; `flight_booking_events` is a full audit trail.
- Errors (`E001`/`E002`), warnings (`W001`), price changes, and Travelfusion `LCP` pending are all explicit states, never silently swallowed; money changes above `ARAMIX_MAX_PRICE_DIFF` need an explicit action.
- Test environment first; env-only switch to production.
- New code is additive: new module, new tables, new routers, new admin feature folder. Existing trip/tour/booking/payment code and the other services are untouched.
- No undocumented Aramix fields or behaviors — every method, object, ID, and status code above is from the PDF.
