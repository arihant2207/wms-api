# DESIGN.md — Warehouse Management System

> DRAFT written before implementation. Update every section to match what is actually built before submission. Anything marked (DECIDE) is a choice still open.

## 1. Interpretation of the brief

A small warehouse is modelled as a 5×5 grid (columns A–E, rows 1–5). A1 is the transfer point; the other 24 locations are storage locations that hold at most one pallet each.

- **Load** = a pallet is created at A1 and moved to a chosen free storage location. Operations are instant, with no shuttle simulation.
- **Unload** = the pallet returns to A1 and leaves warehouse stock. A1 holds nothing afterwards, so no "clear tray" step exists.
- Three roles: Admin, Auditor, Technician. Access rules are enforced on the backend; the UI only mirrors them.
- Synthetic data only. No hardware integration.

## 2. Architecture

```
React + TypeScript (Vite)  --HTTPS/JSON-->  Django REST Framework API  -->  Relational DB
   TanStack Query polling                    JWT auth, role permissions      SQLite (local) / Postgres (hosted)
```

- UI and API are separate repositories and are deployed separately.
- The database is the single source of truth. The UI never computes stock state itself.
- Live updates use polling (every ~4 s, paused while the tab is hidden). This meets the 5-second requirement, keeps the API stateless, and runs on free hosting. Server-sent events or WebSockets are the upgrade path (see section 10).

## 3. Data model

| Table | Key fields |
| --- | --- |
| User | username, password, role (admin / auditor / technician), is_active |
| Location | code (A1–E5, unique), row, col, is_transfer_point |
| Pallet | pallet_number, barcode, product_name, quantity, location (FK), status (in_stock / unloaded), loaded_at, loaded_by, unloaded_at, unloaded_by |
| StockMovement | pallet, type (load / unload), location, performed_by, timestamp |
| Shuttle | identifier, status, battery_percent |

**Database-level constraints (the safety net behind application checks):**

1. One in-stock pallet per location (partial unique constraint on `location` where `status = in_stock`).
2. `pallet_number` unique among in-stock pallets.
3. `barcode` unique among in-stock pallets.
4. `quantity > 0` (check constraint).

**Unload keeps the pallet row** (status = unloaded, `unloaded_at` set) instead of deleting it. This preserves the audit trail and makes the history chart computable. A pallet number or barcode may be reused after the pallet has been unloaded, because a real pallet can return to the warehouse.

## 4. Roles and permissions

| Capability | Admin | Auditor | Technician |
| --- | --- | --- | --- |
| View map, pallet details, shuttle status | yes | yes | yes |
| Load / Unload | yes | no | yes |
| Auditor dashboard | yes | yes | no |
| User administration | yes | no | no |

- Every endpoint has a role-based permission class. Missing or invalid token gives 401; insufficient role gives 403.
- Removing a user's access means setting `is_active = false` (history is kept). Deactivated users are rejected on the next request.
- Admins can assign only the auditor and technician roles. Admin accounts are created by the seed command. (DECIDE)
- Safeguards: an admin cannot deactivate or demote themselves, and the last active admin cannot be removed.
- Password policy: minimum 12 characters.

## 5. API (planned)

```
POST /api/auth/login/ | /api/auth/refresh/    GET /api/auth/me/
GET  /api/locations/                          map data (polled)
POST /api/pallets/load/                       technician, admin
POST /api/locations/{code}/unload/            technician, admin
GET  /api/shuttle/                            all roles
GET  /api/dashboard/summary/                  auditor, admin
GET  /api/dashboard/occupancy-history/        auditor, admin
GET  /api/dashboard/inventory/                auditor, admin
GET  /api/dashboard/activity/                 auditor, admin
     /api/users/  (+ reset-password/)         admin
GET  /health/                                 unauthenticated
```

All errors use one shape: `{ "code": "...", "message": "...", "fields": { "field": ["..."] } }`.
Interactive docs are served at `/api/docs/`.

## 6. Workflows and validation

**Load** (technician or admin) validates, in this order:

1. Destination exists and is a storage location (A1 is rejected).
2. Destination is free.
3. Pallet number and barcode are not already in stock.
4. Quantity is a positive integer; text fields are non-empty and length-limited.

The operation runs in `transaction.atomic` with `select_for_update` on the destination location. If two sessions target the same location, one succeeds and the other receives a clean 409. The database constraint remains the final guard. (Row locking via `select_for_update` is effective on Postgres, while the partial unique constraints protect SQLite.)

**Unload** requires an occupied storage location. Unloading an empty location returns 409 with a readable message.

**Failure handling:** every failure returns the standard error body and the UI shows it as a toast or next to the relevant form field. A stale map (someone else changed the location first) is resolved by the next poll plus the 409 message.

## 7. Occupancy history (chart definition)

- A "day" runs from 00:00 to 24:00 in `Asia/Kolkata`.
- The daily value is the **end-of-day** count: pallets with `loaded_at <= end of day` and (`unloaded_at` is null or `unloaded_at > end of day`).
- Free capacity = 24 minus occupied.
- Values are **computed from pallet timestamps**, not stored in a snapshot table. This keeps the chart consistent with the real data and avoids relying on a scheduled job that free hosting may miss. Today's point uses the live state.
- `seed_demo` generates deterministic backdated pallets (fixed random seed) so the seven-day history is reproducible on a fresh database.

## 8. Frontend decisions

- Vite + React + TypeScript, Tailwind + shadcn/ui, TanStack Query, react-hook-form + zod, Recharts.
- Map cells are real buttons showing the label, a text/icon state ("Free" / "Occupied") and the pallet number, so colour is never the only cue. A1 has a distinct pattern and a "Transfer point" label.
- Pallet details open in a side panel (desktop) or bottom sheet (mobile). Layout is usable at 375 px width.
- Role-aware navigation hides unavailable actions; this is convenience only, never security.

## 9. Assumptions and trade-offs

- Polling instead of WebSockets: simpler and stateless, but bounded by the poll interval and wasteful at large scale.
- JWT stored in browser storage: works across separate UI/API domains, but is exposed to XSS. An httpOnly cookie would be stronger for production. (DECIDE after implementation)
- One shuttle, static values: status and battery are read from the database and are never simulated.
- Single warehouse, fixed 5×5 layout seeded in the database.
- Hosted free tiers sleep when idle, so the first request after inactivity is slow (cold start).

## 10. Deferred work

- Server-sent events or WebSockets for instant updates.
- Audit-log filtering and export.
- Rate limiting and lockout on login.
- Multiple warehouses and shuttles; dynamic grid size.
- Pagination for inventory and activity at larger scale.
