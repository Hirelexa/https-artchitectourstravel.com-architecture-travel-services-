# Pre-Brevo Architecture Audit

Read-only, file-cited inventory of the Artchitectours Travel application, compiled before any Brevo (Sendinblue) integration work begins.

- **Repos inspected:** `ATAT_backend1` · `artchitectours-grid-journey` · `A-T-T`
- **Method:** static code inspection, zero writes
- **Scope:** architecture, data model, forms, email, existing Brevo surface

> **DO NOT IMPLEMENT YET.** This document is analysis only. No files were created, edited, or deployed to produce it. Every claim below is anchored to a file path; anything not directly verified in code is listed as an open question in Section R, not assumed.

---

## Table of Contents

- [A. Current Architecture](#a-current-architecture)
- [B. Frontend Flow](#b-frontend-flow)
- [C. Backend Flow](#c-backend-flow)
- [D. Database / Data Model](#d-database--data-model)
- [E. Customer / Lead Flows & Lifecycle](#e-customer--lead-flows--lifecycle)
- [F. Contact Form Flow](#f-contact-form-flow)
- [G. Newsletter Flow](#g-newsletter-flow)
- [H. Passport Flow](#h-passport-flow)
- [I. Trip / Booking Flow](#i-trip--booking-flow)
- [J. Existing Email System](#j-existing-email-system)
- [K. Existing Brevo Integration](#k-existing-brevo-integration)
- [L. /brevo Admin Page Analysis](#l-brevo-admin-page-analysis)
- [M. External Services](#m-external-services)
- [N. Problems / Gaps](#n-problems--gaps-as-inventoried-not-fixed)
- [O. Recommended Brevo Integration Boundary](#o-recommended-brevo-integration-boundary)
- [P. File-Level Map](#p-file-level-map)
- [Q. Current-State Architecture Diagram](#q-current-state-architecture-diagram)
- [R. Questions / Unknowns to Confirm](#r-questions--unknowns-that-must-be-confirmed)
- [S. Implementation Readiness Assessment](#s-implementation-readiness-assessment)

---

## A. Current Architecture

The product is split across three independently-deployed repositories that share data only through HTTP calls and a common Postgres instance — there is no monorepo, no shared package, no shared types.

| Repo | Role | Stack | Deployed at |
|---|---|---|---|
| `ATAT_backend1` | All backend services (this repo) | Python 3, FastAPI, SQLAlchemy 2, Postgres, Celery/Redis | Docker / ECR (`docker-compose.yml`) |
| `artchitectours-grid-journey` | Public marketing + booking site | TanStack Start (React 19, SSR), Vite, TypeScript, Stripe.js | artchitectours-grid-journey.vercel.app |
| `A-T-T` | Internal admin console (CRM, trip builder, **Brevo panel**) | Vite + React 18 SPA, react-router-dom, Zustand — *not* TanStack despite the similar name | a-t-t.vercel.app |

### Backend: one process, many schemas

Root `main.py` is the real production entry point, not a thin bootstrap. It builds a single combined `FastAPI()` app that either `include_router()`s a service (auth, booking, catalogue, crm, operations — plain `APIRouter`s) or `app.mount()`s it as a nested ASGI app (`tours_service`, `we_travel_service`, `brevo_services` at `/tours`, `/we-travel`, `/brevo`). `trip-service` is mounted at `/api/v1/trip` **and** ships its own container listening on port 8007 in `docker-compose.yml` — it is the one service that runs twice, in two different process topologies.

> **Gap:** `api-gateway/app/main.py` exists and layers real JWT-decoding + role-header injection (`GatewayAuthMiddleware`), but it `importlib.import_module`s `backend.ai-service.app.main` — a package with **zero files in it**. As written, api-gateway cannot boot, and `docker-compose.yml` never runs it. The deployed topology has **no gateway auth layer** in front of root `main.py`.

### Services at a glance

| Service | Purpose | DB engine | Auth model |
|---|---|---|---|
| `auth-service` | Registration/OTP/login/JWT issuance | shared `backend/database.py` | issues JWTs (PyJWT) |
| `booking-service` | Bookings, passengers, Stripe payments, invoices | shared | trusts `x-user-roles` header |
| `catalogue-service` | Legacy trip/destination catalogue, pricing rules | shared | trusts `x-user-roles` header |
| `crm-service` | Standalone customers/leads/subscribers — **orphaned** | shared | trusts `x-user-roles` header |
| `operations-service` | Guides, suppliers, tour assignments | shared | trusts `x-user-roles`/`x-user-id` |
| `trip-service` | Public trip site: listings, inquiries, newsletter, bookings-lite | shared `backend/database.py` | mostly public/unauthenticated |
| `tours_service` | Architecture-tours CMS microsite: destinations, packages, blog, forms, i18n | own engine, schema `tours`, own DSN (`TOURS_DATABASE_URL`) | webhook HMAC only |
| `we_travel_service` | The real SaaS core: CRM, trip authoring, bookings, payments, marketing, network, portal — ~230 endpoints | own engine, schema `we_travel` | real per-request JWT + DB user lookup |
| `brevo_services` | Self-built Brevo-shaped marketing backend — see Section K | own schema `brevo`, inside shared Postgres instance | JWT (verify-only) |
| `workers` | Celery: PDF invoices, webhook delivery. Email/Brevo-sync tasks are **unimplemented stubs** | shared, raw SQL only | n/a (internal) |
| `ai-service` | **Empty** — no files exist; only referenced by the broken api-gateway | — | — |

> **Risk:** Three independent database-connection strategies coexist. `backend/database.py` is shared by auth/booking/catalogue/crm/operations/trip-service/workers. `tours_service` and `we_travel_service` each instantiate their **own** SQLAlchemy engine from their **own** env vars (`TOURS_DATABASE_URL`, `WE_TRAVEL_DB_*`/`DATABASE_URL`), and `we_travel_service/app/config.py` even duplicates that DSN logic a second time in a separate Settings class. Whether all of this lands on one physical Postgres instance depends entirely on `.env` values matching — nothing in code enforces it.

> **Risk:** Stripe **test** secret keys are hardcoded as literal fallback defaults in `backend/booking-service/app/integrations.py:13` and `backend/we_travel_service/app/config.py`. And every service that isn't `we_travel_service` authorizes admin actions purely by trusting an `x-user-roles` header with no signature — safe only behind api-gateway's middleware, which does not currently run.

### Auth, ORM, state, forms — inventory

| Concern | Implementation |
|---|---|
| ORM | SQLAlchemy 2.0.23, three separate `Base`/engine instances (shared, tours, we_travel) |
| Migrations | `alembic` is a dependency but unused — schema changes are idempotent `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` statements scattered through startup `lifespan` hooks |
| Task queue | Celery 5.3.6 + Redis; `arq` also installed but not wired to anything found |
| Frontend state (site) | local `useState` only — no react-query/redux driving any form |
| Frontend state (admin) | Zustand (`useTripsStore`) for the trip wizard; ad hoc `useState` elsewhere |
| Form validation | manual (native `required`); `react-hook-form` + `zod` are installed on the public site but **unused** by any real form |
| Inter-service sync | hand-built HMAC-signed webhook mesh (`realtime/` — bus/handlers/publisher/receiver/stream), copy-pasted near-identically into trip-service, tours_service, we_travel_service |

---

## B. Frontend Flow

Two frontends call five distinct backend base URLs directly by env var — there is no unified API client and no gateway in front of either app.

| Frontend | Env var | Default target | Used for |
|---|---|---|---|
| artchitectours-grid-journey | `VITE_TRIP_API_BASE_URL` | `:8007/api/v1/trip` | inquiries, newsletter, trip listings |
| artchitectours-grid-journey | `VITE_API_BASE_URL` | `:8000/we-travel/api/v1` | bookings, payment confirm |
| artchitectours-grid-journey | `VITE_BREVO_API_BASE_URL` | — | client-side `syncContactToBrevo()` best-effort call |
| artchitectours-grid-journey | `VITE_AUTH_API_BASE_URL` | `:8000` | register/login/OTP |
| A-T-T (admin) | `VITE_API_BASE_URL` | `:8000/we-travel/api/v1` | auth, trips, CRM, bookings, payments, portal |
| A-T-T (admin) | `VITE_TOURS_API_BASE_URL` | `:8000/tours/api` | CMS content, tours-site data |
| A-T-T (admin) | `VITE_TRIP_API_BASE_URL` | `:8000/api/v1/trip` | merged inquiry views |
| A-T-T (admin) | `VITE_BREVO_API_BASE_URL` | `:8000/brevo/api/v1` | the entire `/brevo` admin panel |

> **Gap:** All of these are `VITE_*` variables — Vite bundles them into the client JS by convention, so every base URL is visible to anyone opening devtools on either site. No API keys were found among them (confirmed by direct `.env` read in both repos), so this is a routing-transparency note, not a key-leak.

> **Risk:** `artchitectours-grid-journey/src/lib/api.ts:6-8` sets `process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0"` unconditionally at module load — this disables TLS certificate validation for any outbound request made from the Node/SSR side of this TanStack Start app. Worth confirming this doesn't ship in the production server bundle.

---

## C. Backend Flow

A single inbound request typically fans out across two to four services before a user sees a result — there is no request-scoped transaction spanning them, so each hop commits independently.

### Example: an inquiry, traced through every hop it actually takes

```
1. trip-service     POST /api/v1/trip/inquiries — backend/trip-service/app/main.py:189
2. writes            TripInquiry → trip.inquiries row created
3. cross-schema      raw SQL INSERT into we_travel.contacts (main.py:219-358)
4. cross-schema      raw SQL INSERT into brevo.contacts + brevo.contact_list_memberships (main.py:348-350)
5. background task   send_inquiry_confirmation_email() — email_service.py:126
6. email send        tries Brevo SDK first, falls back to raw smtplib (email_service.py:14-63)
```

> **Gap:** Steps 3–4 are synchronous raw SQL against another service's schema, executed inline in the request handler — no queue, no outbox, no retry, no idempotency key. If either insert fails partway, the inquiry row exists in `trip.inquiries` but not in `we_travel.contacts` or `brevo.contacts`, with nothing to reconcile it later.

---

## D. Database / Data Model

> **Finding:** There is **no single central customer/contact entity.** Five independent, only loosely-related stores of "a person who gave us their email" exist simultaneously.

| Store | Schema.table | Key fields | External ID? | Status |
|---|---|---|---|---|
| Trip inquiries | `trip.inquiries` | name, email, phone, destination, group_size, inquiry_type, message, language, subscribe_newsletter, status | `brevo_contact_id` — see caveat below | active |
| Newsletter (trip site) | `trip.newsletter_subscriptions` | email, created_at | none | active |
| Tours CMS inquiries | `tours.inquiries` | form_type (contact/tour-package/tailor-made/talk/workshop), fields | `brevo_contact_id` (via migration) | active |
| we_travel CRM contact | `we_travel.contacts` | name, email, **status** (LEAD/CUSTOMER enum), **source**, linked Opportunity/pipeline | none | richest model — active |
| Brevo-clone contact | `brevo.contacts` | email (unique), JSON attributes, unsubscribed_via_campaign_id | **local UUID only** — not a real Brevo/Sendinblue ID | active, but self-contained clone |
| crm-service customer/lead/subscriber | `crm.customers`, `crm.leads`, `crm.subscribers` | `Subscriber` uniquely has `gdpr_consent`/`consent_timestamp` | none | **orphaned** — no email sent, disconnected from the rest |

> **Risk — misleading field name:** Every `brevo_contact_id` column in the codebase (`trip.inquiries`, `tours.inquiries`) actually stores the primary key of a row in **`brevo.contacts`** — the self-built local clone described in Section K — **not** a real Sendinblue/Brevo platform contact ID. Any integration work must not assume this column already tracks the real Brevo entity.

### Trip / tour models are fragmented across four services

| Service | Model | Role |
|---|---|---|
| catalogue-service | `Trip`, `Destination`, `Departure` | **appears superseded** — no frontend calls it |
| trip-service | `TripListing`, `TripDetail` | public trip site content, source of the `/contact` enquiry flow |
| we_travel_service | `Trip`, `TripPackage`, `Tour` | admin-authored via the wizard; the actual bookable/priceable trip |
| tours_service | `TourPackage` | architecture-tours CMS microsite listings |

The wizard's `syncTripTours()` (A-T-T `src/features/my-trips/store/useTripsStore.js:678-708`) explicitly cross-writes a `Tour` row in `tours_service` whenever a trip is saved, with an in-code comment explaining this is needed to keep dates visible on the public site's "Scheduled Open Travel Packages" section — a manual patch over the fragmentation rather than a structural fix.

---

## E. Customer / Lead Flows & Lifecycle

> **Not currently implemented.** There is no explicit Visitor → Lead → Inquiry → Qualified → Customer → Participant lifecycle spanning the application. The closest analogue is `we_travel.contacts.status` (a two-value `LEAD`/`CUSTOMER` enum), and it lives inside one service only — it is never updated by trip-service's or tours_service's inquiry-creation paths, and there is no state transition triggered by a booking being completed.

All five entry points in Sections F–I ultimately write to one or more of the five stores in Section D, matched only by email address, with no shared foreign key tying a person's inquiry to their eventual booking.

---

## F. Contact Form Flow

**General Contact Form** — live, wired end-to-end

| | |
|---|---|
| Page | `/contact` |
| Component | `artchitectours-grid-journey/src/routes/contact.tsx:407-462` (default fields; can be overridden by a CMS-defined form via `fetchCmsForm("contact")`) |
| Fields | firstName, lastName, email, phone, destination, groupSize, inquiryType (select), message, language, subscribeNewsletter |
| Validation | native `required` only — no schema library invoked |
| Submit | `handleInquirySubmit` (contact.tsx:186-215) → `createInquiry()` (`lib/api.ts:872-874`) |
| Endpoint | `POST {TRIP_SERVICE_API_BASE_URL}/inquiries` |
| Handler | `backend/trip-service/app/main.py:189-358` |
| DB writes | `trip.inquiries`, then cross-schema upserts into `we_travel.contacts` and `brevo.contacts` + list membership |
| Success UI | inline banner, form reset (contact.tsx:455-462) |
| Email | background confirmation email — Brevo SDK if configured, else SMTP (see Section J) |
| 3rd party | browser also fires a best-effort, non-blocking `syncContactToBrevo()` → `POST {VITE_BREVO_API_BASE_URL}/public/contacts` directly from the client (`lib/api.ts:30-46`) |

> **Open question:** `brevo_services`'s public router (`routers/v1/public.py`) was confirmed to expose `POST /subscribe` — an endpoint named `/public/contacts` was not found in that router during the deep-dive. This needs a direct check before relying on it: either the endpoint exists under a name not yet located, or the client-side call is currently failing silently (it's fire-and-forget, so a 404 would not surface to the user). Flagged for confirmation in Section R.

---

## G. Newsletter Flow

**Newsletter Subscription** — live

| | |
|---|---|
| Page | `/contact#newsletter` — **not** present in the site footer (`Footer.tsx` has no email field) |
| Component | `contact.tsx:658-837` |
| Fields | firstName, lastName, email, phone, destination, groupSize, inquiryType, message, subscribeNewsletter, language |
| Submit | `handleNewsletterSubmit` (contact.tsx:217-246) → `subscribeNewsletter()` (`lib/api.ts:669-720`) — a 3-call client-orchestrated sequence, not a single request |

```
1. POST {TRIP}/newsletter   → writes trip.newsletter_subscriptions
2. POST {TRIP}/inquiries    → every newsletter signup also becomes a full inquiry row
3. syncContactToBrevo()     → best-effort client-side call to brevo_services
```

| | |
|---|---|
| Email | `send_welcome_email()` fired as a background task on new subscription (`trip-service/main.py:432`) |
| Success UI | inline banner (contact.tsx:728-740) |

> **Gap:** Consent/GDPR tracking: `trip.newsletter_subscriptions` and `we_travel.contacts` have no consent-timestamp field. The only model in the codebase that has one (`crm.subscribers.gdpr_consent` / `consent_timestamp`) belongs to the orphaned, unused `crm-service`.

---

## H. Passport Flow

> **Finding:** "Architecture Passport" is **not a membership/loyalty program with its own data model.** It is a third labeled section of the same `/contact` page, submitted through the identical inquiry pipeline as the general contact form.

**Passport Registration** — live, but structurally = contact form

| | |
|---|---|
| Page | `/contact#passport` |
| Component | `contact.tsx:531-656` |
| Fields | firstName, lastName, email, country, phone, interestedIn |
| Submit | `handlePassportSubmit` (contact.tsx:248-276) → the **same** `createInquiry()` used by the general contact form, with `inquiryType: "Passport Registration"` and country/interest folded into the free-text `message` field |
| DB | `trip.inquiries` row, `inquiry_type = "Passport Registration"` — no dedicated `passport_members` table exists anywhere in the backend |

The only other appearance of the word "passport" in the backend is `passportNumber`/`passport_number` on booking participants (`we_travel_service/routers/v1/public_bookings.py:48`, `booking-service/app/models.py`) — a travel-document field on a booking, unrelated to this program.

---

## I. Trip / Booking Flow

**Trip Booking Wizard** — live, requires login

| | |
|---|---|
| Page | `/book/$slug` |
| Component | `book.$slug.tsx` — 4 steps: Package → Participant Info → Add-ons → Payment |
| Fields | buyer (name/email/confirm-email), N participants (name, email, passport number, address, phone, DOB, notes), package selection, add-ons, discount code, payment method |
| Submit | `createBooking()` — called directly from the browser (bypasses SSR server-fn deliberately, to preserve the Authorization header per an in-code comment) → `POST {VITE_API_BASE_URL}/public/bookings` |
| Handler | we_travel_service `routers/v1/public_bookings.py` |
| DB | `we_travel.bookings`, `we_travel.booking_participants` |
| Payment | Stripe Elements client-side (`confirmCardPayment`) → `POST .../public/bookings/confirm-payment`, or bank-transfer path |
| Email | `send_booking_confirmation`, then `send_payment_receipt` + `send_invoice` on payment completion (we_travel_service `services.py`) |

> **Gap:** An enquiry (trip-service, `trip.inquiries`) and a booking (we_travel_service, `we_travel.bookings`) are two completely separate services and schemas, connected by **no foreign key** — only a shared email address, if the visitor used the same one. A person who enquires and later books cannot be traced from one record to the other except by matching email strings by hand.

Discount codes in the wizard are validated **client-side only** against a hardcoded list (`book.$slug.tsx:518-531`) — worth flagging separately from the Brevo scope, but relevant to any future "special offer" automation that assumes server-validated codes.

### Trip authoring → public visibility → enquiry, traced

```
Admin builds trip   A-T-T /create-trip wizard (7 steps) → useTripsStore → we_travel_service /trips
Publish             POST /trips/{id}/publish; if first time public, notify_subscribers_of_new_trip()
                     mass-emails newsletter/lead contacts
Cross-sync           syncTripTours() also writes a Tour row into tours_service so dates show
                     on the public listing
Visitor sees trip    trip-service's own TripListing/TripDetail — a separately maintained copy
                     of the trip content, not the same row
Visitor enquires     /contact → trip-service /inquiries (Section F)
Visitor books        /book/$slug → we_travel_service /public/bookings (unrelated write path)
```

---

## J. Existing Email System

Email is sent from **five independent code paths** — no shared email module exists. Each duplicates the same "try Brevo SDK, fall back to raw SMTP" pattern (or a subset of it) separately.

| Sender | Location | Path tried first | Fallback | Triggered by |
|---|---|---|---|---|
| trip-service | `app/email_service.py:14` | Brevo SDK (`BrevoClient`) | smtplib | new inquiry, new newsletter signup |
| tours_service | `app/services/email.py:6` | smtplib only | — | new CMS inquiry (confirmation copy is oddly branded "We Travel") |
| auth-service | `app/main.py:17-50` | smtplib | **prints OTP to console/log** if SMTP creds absent | OTP send |
| we_travel_service (transactional) | `app/services.py:695` (`EmailService._send`) | SMTP (own `integrations/smtp.py`) | Brevo transactional API | booking confirm, payment receipt, invoice, welcome email, password reset, new-trip subscriber notify, bulk marketing campaign send |
| we_travel_service (CRM reply) | `routers/v1/crm.py:411-450` | smtplib — a **third, independent** copy within the same service | — | `POST /inquiries/reply` |

> **Gap:** Both Celery tasks meant to carry this load off the request path — `send_transactional_email_task` and `sync_crm_to_brevo_task` (`backend/workers/app/tasks.py:87-100`) — are **stubs that only `print()` and sleep**. All real email sends happen synchronously via FastAPI `BackgroundTasks` inside the request-handling process, not through the Celery worker. Any Brevo work should not assume Celery is already the dispatch mechanism.

> **Risk — duplicate-send risk for Brevo:** Because trip-service and we_travel_service each already call Brevo's transactional-email SDK independently (dormant only for lack of an API key today), turning on `BREVO_API_KEY` without consolidating these paths first would activate two or three separate senders simultaneously the moment a key is set.

---

## K. Existing Brevo Integration

> **Central finding:** `backend/brevo_services` is real, mounted, and functioning — but it is a **from-scratch clone of Brevo's product surface built against the app's own Postgres schema**, not a sync layer to the real Brevo/Sendinblue SaaS account. "No Brevo integration exists" and "Brevo is already integrated" are both wrong; the accurate statement is in the table below.

| Brevo capability | What exists in `brevo_services` | Status |
|---|---|---|
| Contacts | full CRUD against local `brevo.contacts` table | local clone |
| Lists | local `brevo.contact_lists` + memberships, retroactive sync against local inquiries | local clone |
| Segments | 5 hardcoded language segments + custom segments, resolved by an in-Python condition matcher (4 allowed fields) | local clone |
| Campaigns | local CRUD, real send loop (per-recipient email), **opens/clicks are `random.random()`** (`services.py:90-101`) | send is real, analytics are fabricated |
| Templates | local CRUD + Cloudinary/disk upload | local clone |
| Automations | local workflow CRUD; "delay" steps recorded but **execute immediately**, no scheduler | local clone, no real timing engine |
| Forms | local CRUD, unrelated to Brevo's actual Forms product | local clone |
| Transactional email | `integrations/brevo.py` — official `sib-api-v3-sdk`, real `TransactionalEmailsApi.send_transac_email` call | real SDK call, but dormant — `BREVO_API_KEY` is empty in `.env` |
| Transactional SMS | `integrations/sms.py` — real Twilio path exists but `twilio` isn't in `requirements.txt` and creds are blank | always falls to mock, writes `mock_sms_log_brevo.txt` |
| Inbound webhooks | `routers/v1/webhooks.py` — its own docstring states it is "NOT a real mailbox integration"; one endpoint expects an already-parsed reply to be POSTed in manually | no real Brevo event ingestion, no signature check |
| CRM / sales pipeline | separate concern — see we_travel_service's built-in Contact/Opportunity/pipeline in Section D | exists, not Brevo-linked |

> **Also found:** `backend/brevo_service` (singular) is a second, empty directory scaffold — no files, not referenced by `main.py` or `docker-compose.yml`. Safe to disregard; not a second implementation.

`seed.py` populates `brevo_services` with 12 fake `@example.com` contacts, 11 fabricated campaigns with invented engagement history, and 3 transactional templates (Inquiry Confirmation, Newsletter Welcome, Reply Acknowledgement) that trip-service and tours_service look up **by name** at send time — these template names are a load-bearing contract other services already depend on.

---

## L. /brevo Admin Page Analysis

Deployed inside A-T-T at `a-t-t.vercel.app/brevo/:section?/:tab?`, routed by `src/pages/BrevoPage.jsx` into 9 live sub-pages: Dashboard, Inquiries, Contacts, Lists, Segments, Campaigns, Templates & Forms, Workflows, Messages, Automation Logs.

| Aspect | Finding |
|---|---|
| Data source | All 9 pages call `src/lib/brevoApi.js`, which hits `{VITE_BREVO_API_BASE_URL}/api/v1/...` — i.e. the real `brevo_services` backend from Section K. **No hardcoded arrays** found in any of the 9 live pages. |
| Auth | `ProtectedRoute` checks only that **a token is present** in `localStorage` — no JWT validation client-side, and **no Brevo-specific role gate**. Any logged-in user reaches the full panel; an `isAdmin()` helper exists in the codebase but is not applied here. |
| Dashboard mock fallback | `BrevoDashboard.jsx:151-184` — when live trips/tours/bookings queries return empty, the page silently substitutes hardcoded fixtures, including fabricated participant names/emails (e.g. `elena.rostova@example.com`). Live and fake data can render identically with no on-screen indicator of which is showing. |
| Dead code | `src/pages/brevo/{ContactsTab,SegmentsTab,CampaignsTab,ListsTab,AutomationsTab,TransactionalTab,FormsTemplatesTab}.jsx` are unused, and import a *second*, endpoint-inconsistent Brevo client embedded in `src/lib/api.js:759-872` — not the live `brevoApi.js`. Not currently a bug (never invoked), but a trap for future edits. |
| Inquiries view | merges two backend sources live (`tours_service` and `trip-service` inquiries) — legitimate aggregation, adds cross-service complexity to keep in mind. |

---

## M. External Services

| Service | Where | Status |
|---|---|---|
| Stripe | booking-service, we_travel_service, book.$slug.tsx (client) | test-mode keys hardcoded as source defaults |
| PayPal | we_travel_service `integrations/paypal.py` | present, env-configured |
| Cloudinary | catalogue-service, brevo_services template uploads | env-configured |
| Twilio | brevo_services `integrations/sms.py` | code path exists, package/creds absent → mock only |
| Gmail SMTP | root `.env`, used by every SMTP fallback above | live credentials configured — this is the **actual** working outbound-email path today |
| Brevo / Sendinblue (real SaaS) | `sib-api-v3-sdk==7.6.0`, `brevo_services/integrations/brevo.py` | SDK wired, `BREVO_API_KEY` empty — **not currently connected to a live account** |
| OpenAI | we_travel_service `integrations/openai.py`, AI routes | env-configured |

---

## N. Problems / Gaps (as inventoried, not fixed)

| Category | Detail |
|---|---|
| Duplicate customer risk | five separate contact-ish stores, deduped only by exact email match within a single service, never across services |
| No central customer ID | no entity that all five stores reference; `brevo_contact_id` points at a local clone, not a portable ID |
| No inquiry↔booking link | enquiries (trip-service) and bookings (we_travel_service) share no foreign key |
| Fragmented trip model | four separate trip/tour tables across catalogue-service, trip-service, we_travel_service, tours_service |
| Missing newsletter consent tracking | the only model with a consent timestamp (`crm.subscribers`) is unused |
| Missing / inconsistent source tracking | `we_travel.contacts.source` exists; `trip.inquiries` has no equivalent field |
| No CRM status propagation | `we_travel.contacts.status` (LEAD/CUSTOMER) is never set by trip-service's or tours_service's inquiry paths |
| Misleading external-ID field | `brevo_contact_id` columns store local clone IDs, not real Brevo IDs — see Section K |
| Duplicate-email risk once Brevo is live | trip-service and we_travel_service already independently call the Brevo transactional SDK; enabling the key today would fire from ≥2 senders at once |
| No real webhook ingestion | `brevo_services/routers/v1/webhooks.py` does not ingest Brevo's actual delivered/opened/clicked/bounced/unsubscribed events, and has no signature verification on the one endpoint it does expose |
| API/security trust gaps | catalogue/crm/operations/trip services trust an unsigned `x-user-roles` header with no gateway in front of them in the deployed topology (api-gateway is non-functional) |
| Client-exposed base URLs | all backend base URLs are bundled into both frontends via Vite `VITE_*` vars (no keys found among them, but routing topology is fully visible client-side) |
| Unreliable cross-service sync | synchronous raw cross-schema SQL writes in the request path (Section C), no outbox pattern despite one existing (the webhook mesh) for a different purpose |
| No retry / idempotency | inquiry creation's contact upserts have no idempotency key; a retried client request can create duplicate contact rows |
| Fabricated analytics | Brevo-clone campaign opens/clicks are randomly generated, and the Brevo admin dashboard falls back to invented demo people when live data is empty — both risk being mistaken for real numbers |
| No audit log | no append-only record of who changed a contact's segment/list/consent status found in any service |
| Secrets in source | Stripe test secret key hardcoded as a fallback default in two files |
| Dead/broken code left in place | api-gateway (unbootable), `ai-service` (empty), `crm-service` (orphaned), catalogue-service's Trip model (unused), A-T-T's duplicate Brevo Tab components + second API client |

---

## O. Recommended Brevo Integration Boundary

Based purely on the shape of what already exists — not a redesign recommendation — the least-disruptive seam is the one component already speaking to the real Brevo SDK:

```
Frontends (unchanged)
    ↓
trip-service / tours_service / we_travel_service (unchanged — keep writing to their own schemas)
    ↓
brevo.contacts / brevo.contact_lists  (kept as-is: the existing local mirror)
    ↓
integrations/brevo.py  ← the seam: today this only sends transactional email
    ↓ (extend here)
Real Brevo Contacts / Lists / Campaigns / Automation APIs
```

This keeps the four content-owning services, both frontends, and the admin panel's API contract (`src/lib/brevoApi.js`) completely untouched. The `brevo` schema already has the right shape to serve as a local outbox/cache in front of the real API, which is a smaller change than routing every inquiry-creation code path directly at Brevo.

> **Note — decision to make later, not now:** The main open design question for that future work is whether `brevo.contacts` becomes an authoritative outbox (write locally, sync to Brevo async) or a read-through cache (write to Brevo first, mirror locally) — both are compatible with the existing schema, and the choice isn't answerable from the code alone.

Two prerequisites this audit surfaces, not to be started yet: consolidating the three-to-five independent transactional-email senders in Section J before a live API key is set, and deciding what `brevo_contact_id` should mean going forward given it currently points at the local clone in three tables.

---

## P. File-Level Map

| Feature | Frontend file | API route | Backend handler | DB model | External service |
|---|---|---|---|---|---|
| Contact form | `artchitectours-grid-journey/src/routes/contact.tsx` | `POST /inquiries` | `trip-service/app/main.py:189` | `trip.inquiries` | Brevo SDK / SMTP |
| Newsletter | `contact.tsx#newsletter` | `POST /newsletter`, `POST /inquiries` | `trip-service/app/main.py:390,189` | `trip.newsletter_subscriptions` | Brevo SDK / SMTP |
| Passport | `contact.tsx#passport` | `POST /inquiries` | `trip-service/app/main.py:189` | `trip.inquiries` (typed) | same as contact |
| Trip booking | `artchitectours-grid-journey/src/routes/book.$slug.tsx` | `POST /public/bookings` | `we_travel_service/app/routers/v1/public_bookings.py` | `we_travel.bookings`, `booking_participants` | Stripe |
| Register/Login | `register.tsx`, `login.tsx` | `/api/v1/auth/*` | `auth-service/app/main.py` | `auth.users`, `auth.sessions` | Gmail SMTP (OTP) |
| Trip wizard | A-T-T `src/features/my-trips/*` | `/trips`, `/trips/{id}/publish` | `we_travel_service/app/routers/v1/trips.py` | `we_travel.trips`, `trip_packages` | Cloudinary (photos) |
| /brevo admin | A-T-T `src/pages/brevo/*`, `src/lib/brevoApi.js` | `/brevo/api/v1/*` | `backend/brevo_services/app/routers/v1/*` | schema `brevo` | Brevo SDK (transactional only) |
| Marketing campaign send | A-T-T `BrevoCampaignsPage.jsx` | `POST /campaigns/{id}/send` | `brevo_services/routers/v1/campaigns.py` | `brevo.campaigns`, `campaign_sends` | SMTP / Brevo SDK |

---

## Q. Current-State Architecture Diagram

```
                         FRONTENDS (2 repos, no shared client)
   ┌────────────────────────────────┐   ┌──────────────────────────────┐
   │ artchitectours-grid-journey     │   │ A-T-T admin                  │
   │ /contact · /book/:slug          │   │ /brevo · /create-trip         │
   └───────────────┬──────────────┬─┘   └───┬───────────┬────────────┬─┘
                    │              │         │           │            │
        inquiries/  │   bookings   │   full CRUD    CRM/trips/    CMS content
        newsletter   │             │  (Brevo panel)  payments
                    ▼              ▼         ▼           ▼            ▼
   ┌──────────────────────────────────────────────────────────────────────┐
   │            ATAT_backend1 — one FastAPI process (root main.py)        │
   │                                                                       │
   │  ┌────────────┐   cross-schema   ┌────────────────┐                  │
   │  │trip-service │───── upsert ───▶│ we_travel_service│◀── publish sync │
   │  │inquiries/    │                 │ CRM/bookings/    │────┐          │
   │  │newsletter    │                 │ payments/trips    │    ▼          │
   │  └──────┬───────┘                 └──────────────────┘  tours_service │
   │         │  cross-schema upsert                          CMS/packages  │
   │         ▼                                                             │
   │  ┌────────────────┐         dormant, no API key         ┌──────────┐ │
   │  │ brevo_services   │───────────────────────────────────▶│ (unused) │ │
   │  │ local Brevo-      │                                    └──────────┘ │
   │  │ shaped clone      │                                                 │
   │  └────────────────┘                                                  │
   │                                                                       │
   │   trip-service, we_travel_service, tours_service all also send        │
   │   email via ───────────────────────▶  Gmail SMTP (live path today)    │
   │   we_travel_service also charges ──▶  Stripe                          │
   └──────────────────────────────────────────────────────────────────────┘
                                        │
                                        ▼
                         Real Brevo / Sendinblue SaaS
                         (not currently connected)
```

---

## R. Questions / Unknowns That Must Be Confirmed

1. Does `brevo_services/routers/v1/public.py` actually expose `POST /public/contacts`? The deep-dive located only `POST /subscribe` in that router — the production site's client-side `syncContactToBrevo()` call targets a path that may not exist, and would fail silently since it's fire-and-forget.
2. What is the client's real Brevo account structure (exact list names, segment definitions, automation trigger logic) — the screenshots mentioned in the brief show step-by-step logic that isn't visible in the images and cannot be inferred from this codebase.
3. Which of the five contact-ish stores in Section D should become the system of record once Brevo sync exists — this is a decision, not something the code answers.
4. Is `catalogue-service`'s `Trip`/`Destination` model genuinely dead, or does something outside these three repos still call it?
5. Is api-gateway meant to be revived (fixing the missing `ai-service` import) as the real auth boundary, or was it abandoned in favor of the direct-mount topology in root `main.py`?
6. Does the client want the multi-domain form/workflow structure mentioned in the brief (artchitectourstravel.com, artchitectours.com, .es, .cat, .com.br, …) mapped to these same backend services, or are some of those domains on entirely separate infrastructure not present in these repos?
7. Is `we_travel_service`'s `Contact.status` (LEAD/CUSTOMER) intended to become the lifecycle field referenced in Section E, or is a new model expected?

---

## S. Implementation Readiness Assessment

### Known

- The exact seam where real Brevo API calls belong (`brevo_services/app/integrations/brevo.py`) and that it already uses the official SDK correctly for transactional email.
- Every current form/entry point, its endpoint, its DB writes, and whether it already sends an email — so no accidental duplicate sends are introduced blind.
- That five email-sending code paths already exist and would all need to be accounted for before a live `BREVO_API_KEY` is set.
- That `brevo_contact_id` fields exist today but point at the local clone, not a real Brevo ID — so schema changes, not just new columns, will likely be needed.
- The full data-model fragmentation across trip/customer entities, which determines how big a "sync a contact to Brevo" job really is.

### Unknown

- The real Brevo account's exact list/segment/automation configuration (only visible in the client's screenshots, and explicitly not to be inferred).
- Whether the client wants brevo_services kept as a local mirror or replaced outright by direct API calls.
- Whether the currently-dormant `syncContactToBrevo()` client call is a bug to fix or a path to remove.
- Business rules for merging the five existing contact stores into one system of record.

> **DO NOT IMPLEMENT YET.** Per the brief, no code was written or changed to produce this audit. The next step, when the client's Brevo account structure is available for cross-reference, is a design conversation about the boundary in Section O — not an implementation start.

---

*Compiled from static inspection of ATAT_backend1, artchitectours-grid-journey, and A-T-T — zero writes performed.*
