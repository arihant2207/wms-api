# DESIGN.md — Warehouse Management System

> Updated to reflect the implemented system.

## 1. Interpretation of the brief

A small warehouse is modelled as a 5×5 grid (columns A–E, rows 1–5). `A1` is the transfer point; the other 24 locations are storage locations that hold at most one pallet each.

- **Load** = a pallet is created at `A1` and moved to a chosen free storage location. Operations are instant, with no shuttle simulation.
- **Unload** = the pallet returns to `A1` and leaves warehouse stock. `A1` holds nothing afterwards, so no "clear tray" step exists.
- Three roles: `admin`, `auditor`, `technician`. Access rules are enforced on the backend; the UI only mirrors them.
- Synthetic data only. No hardware integration.

## 2. Architecture

```
React + TypeScript (Vite)  --HTTPS/JSON-->  Django REST Framework API  -->  Relational DB
   fetch + interval polling                 JWT auth (SimpleJWT)           SQLite (local) / Neon Postgres (hosted)
```

- UI (`https://wms-ui-olive.vercel.app`) and API (`https://wms-api-v9qu.onrender.com`) are separate repositories and are deployed separately.
- The database is the single source of truth. The UI never computes stock state itself.
- Live updates use polling, paused while the tab is hidden: every **3 s** on `/operations` (so changes from another session appear within 5 s under normal conditions; the map also refreshes when the tab becomes visible and requests do not overlap) and every **30 s** on `/dashboard`. Server-sent events or WebSockets are the upgrade path (see section 10).

## 3. Data model

| Table | Key fields |
| --- | --- |
| User | `username`, `password`, `role` (`admin` / `auditor` / `technician`), `is_active`, `date_joined` |
| Location | `code` (`A1`–`E5`, unique), `row`, `col`, `is_transfer_point` |
| Pallet | `pallet_number`, `barcode`, `product_name`, `quantity`, `location` (FK), `status` (`in_stock` / `unloaded`), `loaded_at`, `loaded_by`, `unloaded_at`, `unloaded_by` |
| StockMovement | `pallet`, `type` (`load` / `unload`), `location`, `performed_by`, `timestamp` |
| Shuttle | `identifier`, `status`, `battery_percent` |

**Database-level constraints (the safety net behind application checks):**

1. One in-stock pallet per location (partial unique constraint on `location` where `status = in_stock`).
2. `pallet_number` unique among in-stock pallets.
3. `barcode` unique among in-stock pallets.
4. `quantity > 0` (check constraint).

**Unload keeps the pallet row** (`status = unloaded`, `unloaded_at` set) instead of deleting it. This preserves the audit trail and makes the history chart computable. A pallet number or barcode may be reused after the pallet has been unloaded, because a real pallet can return to the warehouse.

## 4. Roles and permissions

| Capability | Admin | Auditor | Technician |
| --- | --- | --- | --- |
| View map, pallet details, shuttle status | yes | yes | yes |
| Load / Unload (controls on `/operations`) | yes | no | yes |
| Auditor dashboard (`/dashboard`) | yes | yes | no |
| User administration (`/admin/users`) | yes | no | no |

- Every endpoint has a role-based permission class (`IsTechnicianOrAdmin`, `IsAuditorOrAdmin`, `IsAdmin`, or authenticated for read-only map/shuttle/me). Missing or invalid token gives `401`; insufficient role gives `403`.
- Removing a user's access means setting `is_active = false` (history is kept). Deactivated users are rejected on the next request.
- Password reset revokes previously issued access and refresh tokens: SimpleJWT `CHECK_REVOKE_TOKEN` is enabled (`hash_password` claim checked on access tokens), and `RevokeAwareTokenRefreshSerializer` enforces the same claim on `POST /api/auth/refresh/` (which SimpleJWT's built-in `TokenRefreshSerializer` does not check).
- Admins can create and assign only `auditor` and `technician` roles (`role_not_allowed` otherwise). Admin accounts are created by `seed_demo`.
- Safeguards: an admin cannot change their own role (`cannot_change_own_role`), an admin account's role cannot be changed (`cannot_change_admin_role`), an admin cannot deactivate their own account (`cannot_deactivate_self`), and the last active admin cannot be deactivated (`cannot_deactivate_last_admin`).
- Password policy: 12–128 characters, no leading or trailing whitespace on user create and password reset (and no whitespace in `seed_demo`), plus Django's built-in password validators (`UserAttributeSimilarityValidator`, `MinimumLengthValidator(12)`, `CommonPasswordValidator`, `NumericPasswordValidator`).

## 5. API

```
GET  /health/                                 unauthenticated
GET  /api/schema/ | /api/docs/                unauthenticated (OpenAPI schema & Swagger UI)
POST /api/auth/login/ | /api/auth/refresh/    unauthenticated (JWT obtain / refresh)
GET  /api/auth/me/                            authenticated (all roles)
GET  /api/locations/                          authenticated (all roles)
POST /api/pallets/load/                       technician, admin
POST /api/locations/{code}/unload/            technician, admin
GET  /api/shuttle/                            authenticated (all roles)
GET  /api/dashboard/summary/                  auditor, admin
GET  /api/dashboard/occupancy-history/?days=7 auditor, admin (days 1..31, default 7)
GET  /api/dashboard/inventory/                auditor, admin (limit/offset, default 50, max 100)
GET  /api/dashboard/activity/?limit=20        auditor, admin (limit 1..100, default 20)
GET|POST /api/users/                          admin
GET|PATCH /api/users/{id}/                    admin
POST /api/users/{id}/reset-password/          admin
```

All errors use one shape: `{ "code": "...", "message": "...", "fields": { "field": ["..."] } }`.

`POST /api/auth/login/` is rate-limited via DRF `ScopedRateThrottle` (`throttle_scope = "login"`, default `10/min`, configurable via `LOGIN_THROTTLE_RATE`); 429 responses use the same `{code, message, fields}` format (`code: "throttled"`). HSTS is controlled by `DJANGO_SECURE_HSTS_SECONDS` (default `0`) when `DJANGO_DEBUG=false`.

## 6. Workflows and validation

**Load** (`POST /api/pallets/load/`, technician or admin) validates:

1. Serializer validation first (`LoadPalletSerializer`): non-empty trimmed strings (`pallet_number` ≤ 50, `barcode` ≤ 64, `product_name` ≤ 120) and `quantity` integer `1..1,000,000`.
2. Inside `transaction.atomic` with `select_for_update` on the destination `Location`:
   - Destination exists (`404 location_not_found`) and is not `A1` (`400 transfer_point_not_storage`).
   - Destination is free (`409 location_occupied`).
   - `pallet_number` not already in stock (`409 pallet_number_in_use`).
   - `barcode` not already in stock (`409 barcode_in_use`).
   - Database `IntegrityError` fallback maps constraint violations to the same `409` codes.

(Row locking via `select_for_update` is effective on Postgres, while the partial unique constraints protect SQLite.)

**Unload** (`POST /api/locations/{code}/unload/`, technician or admin) validates inside `transaction.atomic` with `select_for_update`:

- Location exists (`404 location_not_found`) and is not `A1` (`400 transfer_point_not_storage`).
- Location has an in-stock pallet (`409 location_empty`).

**Failure handling:** every failure returns the standard `{code, message, fields}` error body. The UI maps `fields` under the matching inputs and shows non-field errors in an alert in the Load dialog or detail panel. On `409 location_occupied` or `409 location_empty`, the Operations screen refetches `/api/locations/` so the map matches the server.

## 7. Occupancy history (chart definition)

- A "day" runs from 00:00 to 24:00 in `Asia/Kolkata`.
- Past days (`basis: "end_of_day"`) report the **end-of-day** count: pallets with `loaded_at <= end of day` and (`unloaded_at` is null or `unloaded_at > end of day`).
- Today's point (`basis: "live"`) uses the live `in_stock` count.
- Free capacity = `storage_locations` (24) minus `occupied` (clamped at 0).
- Values are **computed from pallet timestamps**, not stored in a snapshot table. This keeps the chart consistent with the real data and avoids relying on a scheduled job that free hosting may miss.
- `GET /api/dashboard/occupancy-history/?days=7` accepts `days` in `1..31` and returns `{ "definition": "...", "history": [...] }`.
- `seed_demo` creates backdated sample pallets relative to the time of the first seeding. Seeding again does not regenerate them. Past days are computed from these and any later pallet timestamps, and today is the live count. On a fresh database the chart shows the sample variation; on the long-running hosted demo it becomes flat if there is no new activity.

## 8. Frontend decisions

- Built with **Vite + React + TypeScript**, **React Router**, plain CSS (`src/index.css`), native `fetch` wrapper (`src/api/client.ts` with automatic single-retry 401 token refresh), and a custom plain **SVG** occupancy chart (`OccupancyChart.tsx`) with a toggleable data table.
- Map cells are real `<button>` elements showing the location code, a text/icon state (`⇄ Transfer point`, `○ Free`, `■ Occupied`), and the pallet number + truncated product name (with `title` tooltip), so colour is never the only cue. `A1` is disabled and non-selectable.
- All roles can open `/operations`; auditors are read-only. Cell details show beside the grid and stack below it on narrow screens (`<= 768 px`). Load opens a dialog with a destination selector listing free storage locations. Shuttle status has its own page at `/shuttle`.
- Role-aware navigation hides unavailable routes; this is convenience only, never security. Disallowed routes render a clear "Not allowed" page.

## 9. Assumptions and trade-offs

- Polling instead of WebSockets: simpler and stateless, but bounded by the poll interval (3 s on Operations, 30 s on Dashboard).
- JWT stored in in-memory state + `sessionStorage` (not `localStorage`): works across separate UI/API domains and clears when the browser tab closes, though still exposed to XSS compared to `httpOnly` cookies.
- One shuttle, static values: status and battery are read from the database and are never simulated.
- Single warehouse, fixed 5×5 layout seeded in the database.
- Hosted free tiers (Render) sleep when idle, so the first request after inactivity can be slow (cold start).

## 10. Deferred work

- Server-sent events or WebSockets for instant updates.
- Audit-log filtering and export.
- Account lockout on repeated failed logins.
- Multiple warehouses and shuttles; dynamic grid size.
- Pagination for activity at larger scale.

## 11. Known limitations

- **Public API docs:** `/api/schema/` and `/api/docs/` are unauthenticated (`AllowAny`).
- **Default `/admin/` path:** Django admin is mounted at `/admin/`.
- **In-memory per-process throttling:** `ScopedRateThrottle` uses Django's default `LocMemCache`, which is per-process and not shared across multiple workers. In addition, DRF's `NUM_PROXIES` is left unset (`None`) rather than guessing the proxy hop count: when `NUM_PROXIES` is `None`, DRF's `BaseThrottle.get_ident()` uses the entire `X-Forwarded-For` header string if present (otherwise `REMOTE_ADDR`), which relies on the reverse proxy to strip or normalize spoofed `X-Forwarded-For` headers.
- **Not verified:** Real Postgres concurrency and the `IntegrityError` fallback path are not verified.
