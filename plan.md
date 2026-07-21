# Merge Trip, Tour, Admin-Portal & Backend into One Monorepo

## Context

Four separate git repos currently make up one product: a Python/FastAPI backend
(`ATAT_backend1`) and three React frontends — a public "trip" booking site
(`artchitectours-grid-journey`), a public "tour" marketing site
(`architectural-canvas`), and an internal "admin-portal"/ops backoffice
(`A-T-T`). They already share a backend and CORS allow-list by convention
(fixed dev ports 5173/5174/5175) but live in unrelated repos with duplicated
API-client code, inconsistent tooling, and no shared packages. The goal is to
unify these into one well-organized, maintainable monorepo while preserving
all existing functionality.

Decisions confirmed with the user:
- **Backend**: restructure only. Move everything into the monorepo as-is and
  fix concrete bugs (broken gateway, wildcard CORS, spoofable admin header,
  mismatched JWT secrets, missing `.env.example`, stale docker-compose).
  Do **not** consolidate the duplicated business-domain services
  (catalogue/booking/trip-service/tours_service vs. `we_travel_service`) in
  this pass — that's flagged as a documented follow-on initiative.
- **Frontend tooling**: adopt **pnpm workspaces** as the single package
  manager (replacing Bun in the two TanStack apps and npm in admin-portal),
  and extract `packages/shared-api-client` + `packages/shared-auth`. Leave
  each app's React version, routing framework, and Tailwind version as-is —
  no framework alignment in this pass.

---

## 1. Current Architecture Summary

**Backend (`ATAT_backend1`, Python 3 / FastAPI, not Node)** — `main.py` is the
real entrypoint: it dynamically mounts, in one process:
- Older per-domain microservices as routers: `auth-service`, `catalogue-service`,
  `booking-service`, `crm-service`, `operations-service`, `trip-service`
  (backend/*-service/app/main.py), each under `/api/v1/*`.
- Two independent, more complete sub-apps: `tours_service` (mounted at `/tours`)
  and `we_travel_service` (mounted at `/we-travel`) — the latter is the
  largest, newest, and most actively developed part of the system, and is a
  near-complete parallel re-implementation of everything the older services
  already do (its own Users/Trips/Bookings/CRM/Guides/Suppliers/CMS/AI models).
- A separate `api-gateway/app/main.py` exists but is **dead code**: it imports
  a nonexistent `backend.ai-service.app.main` and `main.py` never invokes it.

Shared Postgres DB `travel_os` with 7 schemas (`auth`, `catalogue`, `booking`,
`crm`, `operations`, `trip`, `tours`, `we_travel`) — three of these
(`trip`/`tours`/`we_travel`) independently model Trips/Destinations, i.e. the
same business concepts exist three times with different shapes.

**Frontends** (confirmed via port-pinning comments cross-referencing each
other and the backend's CORS list):

| Repo | Role | Stack | Auth | Port |
|---|---|---|---|---|
| `artchitectours-grid-journey` | **Trip** — public booking site | React 19, TS, TanStack Start/Router/Query, Tailwind v4, shadcn, Bun | none (public) | 5173 |
| `architectural-canvas` | **Tour** — public marketing site | Same stack as above (near-identical scaffold) | none (public) | 5174 |
| `A-T-T` | **Admin-portal** — CRM/ops backoffice | React 18, Vite 5, React Router v6, Tailwind v3, Zustand, plain JSX, npm | localStorage JWT + refresh-token dance | 5175 |

Each frontend has its own hand-rolled fetch client (`src/lib/api.js` /
`api.ts` / `api/client.ts`+`types.ts`) independently calling the same three
backend origins (`we-travel`, `tours`, `trip-service`), with near-identical
error-handling logic implemented three times.

## 2. Identified Gaps & Risks

1. **No effective authentication on most mounted services.** JWT verification
   only lives in the dead `api-gateway`. `trip-service`'s `require_admin()`
   trusts a raw, client-supplied `X-User-Roles` header with no signature
   check — trivially spoofable admin access today.
2. **Mismatched JWT config**: `auth-service` uses `JWT_SECRET`/`JWT_ALGORITHM`;
   `we_travel_service` uses a separately-named `SECRET_KEY` with its own
   hardcoded fallback default (`"your-super-secret-key-replace-this"`) —
   tokens minted by one aren't guaranteed valid in the other.
3. **Inconsistent CORS**: `trip-service` uses wildcard `allow_origins=["*"]`
   while other services use curated allow-lists.
4. **Triplicated business domain** (catalogue/booking/trip-service vs.
   tours_service vs. we_travel_service) — documented as a known gap, explicitly
   **not** resolved in this migration per user decision; recommend a follow-on
   initiative once the monorepo restructuring is stable.
5. **Docker Compose is stale**: references 6 Dockerfiles that don't exist and
   omits `tours_service`/`we_travel_service` entirely — doesn't reflect real
   runtime topology.
6. **No CI anywhere**, no root `.env.example`, stray one-off migration/debug
   scripts committed at repo roots (`add_is_featured_to_destination.py`,
   `query_enum.py`, `update_status.py`), `__pycache__` tracked in git.
7. **~50 dead, unrouted pages** in `A-T-T/src/pages` duplicating the public
   trip site's destination pages — leftover from an earlier fork, not wired
   into `App.jsx`.
8. **Three divergent JS toolchains** (Bun + npm, mixed lockfiles, React 18 vs
   19, Tailwind v3 vs v4) and **zero ESLint config in admin-portal** while the
   two public sites share one.

## 3. Recommended Final Architecture

Host repo: rename/repurpose `ATAT_backend1` as the monorepo root (largest,
most active history).

```
travel-os/
├── apps/
│   ├── backend/          # from ATAT_backend1 (main.py, backend/, unchanged internals; api-gateway removed)
│   ├── admin-portal/     # from A-T-T
│   ├── trip/             # from artchitectours-grid-journey
│   └── tour/             # from architectural-canvas
├── packages/
│   ├── shared-api-client/  # typed fetch clients for we-travel / tours / trip-service origins
│   └── shared-auth/        # token storage + refresh-token logic (consumed by admin-portal only, for now)
├── pnpm-workspace.yaml
├── package.json
├── docker-compose.yml     # rewritten to match real topology
├── .env.example
└── README.md
```

`packages/shared-api-client` and `shared-auth` are built with **tsup** to
`dist/` (ESM + `.d.ts`), so the plain-JSX admin-portal consumes compiled JS
like any npm package while the two TS apps get full types. Each app keeps its
own env-driven base URLs; the shared client takes `baseUrl` and an optional
`getToken`/`onAuthFailure` callback as factory params, so trip/tour (public,
no auth) and admin-portal (authenticated) both fit the same client shape.

## 4. Step-by-Step Migration Plan

**Phase 0 — Prep (fully reversible)**
1. Create branch `monorepo-migration` off `trips_apis` in `ATAT_backend1`.
2. Install `git-filter-repo`.
3. Tag `pre-monorepo-migration` in all 4 repos, push tags — this is the
   rollback anchor.

**Phase 1 — Restructure backend in place**
4. `git mv main.py backend requirements.txt uploads → apps/backend/`; move
   `.env`-derived template into a new committed `apps/backend/.env.example`
   (placeholder values only); `git rm -r --cached` any tracked `__pycache__`.
5. Grep for `os.getcwd()`/bare relative paths that would break after the move
   and fix to be relative to `Path(__file__).parent`.
6. Apply the backend bug fixes now (§6), *before* frontends are merged in, so
   the backend is already correct when frontends start pointing at it.
7. Commit; verify `apps/backend` still boots (`uvicorn main:app` from that dir).

**Phase 2 — Merge frontend repos with history preserved (one at a time)**
For each frontend repo: clone it standalone, run
`git filter-repo --to-subdirectory-filter apps/<name>` on the clone (rewrites
all paths under the target prefix, preserving full commit history), then add
that rewritten clone as a temporary remote in the monorepo and
`git merge --allow-unrelated-histories`. This never touches the original
GitHub repos — only throwaway local clones.

8. **Trip** (`artchitectours-grid-journey` → `apps/trip`) first — simplest,
   no auth, validates the pnpm workspace + shared-client plumbing.
9. **Tour** (`architectural-canvas` → `apps/tour`) — same pattern.
10. **Admin-portal** (`A-T-T` → `apps/admin-portal`) last — most complex
    (auth, most features), benefits from the workspace scaffolding already
    proven by steps 8–9.
11. Spot-check `git log --follow` on a file from each app to confirm history
    carried over correctly.

**Phase 3 — pnpm workspace + shared packages**
12. Add `pnpm-workspace.yaml` (`apps/*`, `packages/*`) and root `package.json`.
13. Convert each app from Bun/npm to pnpm; remove `bun.lock`/`package-lock.json`,
    generate one root `pnpm-lock.yaml`.
14. Scaffold `packages/shared-api-client` and `packages/shared-auth` (see §5),
    refactor each app's `api.js`/`api.ts`/`client.ts` into a thin wrapper.
15. Update per-app configs for new location: verify ports still pinned
    (5173/5174/5175 unchanged), path aliases resolve, `.env`/`.env.example`
    per app, `vercel.json` root-directory settings.

**Phase 4 — Backend topology, CI, docs**
16. Rewrite `docker-compose.yml` to match real runtime topology (§7).
17. Add `.github/workflows/ci.yml`: lint+build matrix over the 3 JS apps,
    pytest for `tours_service` (the only service with real tests today).
18. Write root `README.md` documenting the layout and explicitly calling out
    the triplicated-services gap (§2.4) as a known, deferred issue.
19. Consolidate `.gitignore`, add root `.editorconfig`, give admin-portal its
    own ESLint config modeled on the TanStack apps' (JS variant, no
    TS-specific plugins).

**Phase 5 — Validation and cutover**
20. Run all 3 frontends + backend locally from the monorepo; smoke-test each
    (login flow in admin-portal, public listing pages in trip/tour).
21. PR `monorepo-migration` into the new canonical branch, get it reviewed.
22. Deploy to a staging/preview environment first; keep the old repos as the
    production source of truth until confidence is established.
23. Only after a successful soak period: **archive** (not delete) the 3 old
    frontend repos and old backend branches for at least one release cycle.
24. Repoint deploy targets: admin-portal's existing Vercel project → Root
    Directory `apps/admin-portal`; trip/tour → their Nitro/Cloudflare targets
    with Root Directory `apps/trip` / `apps/tour` respectively.

## 5. Shared Package Design

**`packages/shared-api-client`**: `createWeTravelClient({baseUrl, getToken})`,
`createToursClient({baseUrl})`, `createTripServiceClient({baseUrl})` factories
consolidating the three near-identical hand-rolled fetch wrappers currently in
`A-T-T/src/lib/api.js`, `artchitectours-grid-journey/src/lib/api.ts`, and
`architectural-canvas/src/lib/api/client.ts`+`types.ts`. Response/request
types that are near-duplicated across the two TanStack apps move into
`src/types/` here (verify field-for-field equivalence before consolidating,
to avoid silently changing either app's contract).

**`packages/shared-auth`**: extracts admin-portal's existing `storage` object
(`artch.access_token`/`artch.refresh_token`/`artch.user` localStorage keys) and
single-flight refresh-token logic verbatim, parameterized by a storage-key
prefix (default `"artch."` for zero behavior change) and a refresh endpoint.
Only admin-portal wires this in for now; trip/tour stay unauthenticated and
untouched, but the package exists now so it isn't re-extracted later.

Each app keeps admin-portal-only or app-specific endpoints (CRM, payments,
reports, network, my-trips-wizard, etc.) as local additions layered on top of
the shared clients — those don't move into the shared package.

## 6. Backend Bug Fixes Bundled Into This Pass

1. **Remove `api-gateway/`** entirely — confirmed dead code, never invoked.
   Document in README why (originally meant to be the single verified
   ingress; a future gateway can be rebuilt once service consolidation
   happens).
2. **Unify JWT secret env var naming**: standardize on `JWT_SECRET`/
   `JWT_ALGORITHM` (majority convention, from `auth-service/app/security.py`);
   change `we_travel_service/app/config.py` to source its signing key from
   the same env var, and fail fast (raise) if unset rather than falling back
   to a hardcoded default string.
3. **Fix `trip-service`'s wildcard CORS** — replace `allow_origins=["*"]`
   with the same explicit origin list `we_travel_service` uses, ideally both
   reading from one shared `CORS_ORIGINS` env var.
4. **Fix `trip-service`'s spoofable admin check** — replace trust of the raw
   `X-User-Roles` header with real JWT decode/verify (mirroring
   `auth-service/app/security.py`'s verify logic), checking the actual
   roles claim embedded in a signed token.
5. **Add `apps/backend/.env.example`** mirroring every key in the real `.env`
   (Postgres, DB fallback vars, Redis, JWT, SMTP, Cloudinary) with placeholder
   values.
6. **Remove tracked `__pycache__`** and relocate stray root scripts
   (`add_is_featured_to_destination.py`, `query_enum.py`, `update_status.py`)
   into `apps/*/scripts/adhoc/` with a note that they're one-off/already-applied.

## 7. Deployment Plan

Rewrite `docker-compose.yml` to reflect that `main.py` is one process
mounting everything (not 9 separate microservices): keep `postgres`, `redis`,
and `workers` (a genuinely separate Celery process) as real containers; add
one `backend` service built from a new `apps/backend/Dockerfile`
(`python:3.11-slim`, install `requirements.txt`, `uvicorn main:app`) replacing
the 6 phantom per-service containers. Frontends: admin-portal keeps its
existing Vercel project (Root Directory → `apps/admin-portal`); trip/tour
move to their Nitro/Cloudflare targets with Root Directory set to `apps/trip`
/ `apps/tour` respectively — both platforms support pnpm-workspace monorepos
natively via per-project root-directory configuration.

## 8. Rollback / Safety

All destructive-looking steps happen on a side branch against throwaway local
clones — the original 4 GitHub repos are never pushed to or modified until
Phase 5. `pre-monorepo-migration` tags in each repo are the rollback anchor.
Post-cutover, old repos are archived (not deleted) and old deploy pipelines
kept paused-but-configured for one release cycle, so a revert is "flip the
deploy target back," not "reconstruct from scratch." Since backend business
logic/schemas aren't changing, the shared `travel_os` Postgres DB isn't at
risk — only the JWT/CORS/admin-check fixes change runtime behavior, and those
must ship as one atomic deploy (not straddled across old/new) to avoid a
window where some requests hit the old spoofable check against the same DB.

## 9. Verification

- Boot `apps/backend` locally (`uvicorn main:app`), confirm `/health` and one
  endpoint from each of auth/we_travel/tours/trip-service responds.
- Run `pnpm install` at repo root, `pnpm --filter trip dev` /
  `--filter tour dev` / `--filter admin-portal dev`, confirm each still binds
  to its pinned port and loads.
- Manually smoke-test: admin-portal login (issues JWT via unified secret,
  survives refresh), a public listing page on trip and tour sites hitting the
  shared API client.
- `git log --follow` on one file per merged app to confirm history preserved.
- CI green: lint+build for all 3 JS apps, pytest for `tours_service`.
