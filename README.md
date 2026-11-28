# IITB Warehouse Management System (WMS)

Django 5 + Django REST Framework backend for the 5×5 grid Warehouse Management System.

## Live Deployment

- **API**: `https://wms-api-v9qu.onrender.com` (Swagger UI at `/api/docs/`, health check at `/health/`)
- **UI**: `https://wms-ui-olive.vercel.app`

> **Note:** The API runs on Render's free tier and sleeps when idle, so the first request after inactivity can be slow (cold start).

## Setup (Local)

**Supported Python version:** Python 3.12+ (verified on Python 3.13.1).

1. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   ```
2. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
3. Configure environment variables (see `.env.example`):
   - `DJANGO_DEBUG=true` is **only for local runs** (when `DJANGO_DEBUG` is unset or `false`, `DJANGO_SECRET_KEY` is required).
   - `DJANGO_ALLOWED_HOSTS` (default `localhost,127.0.0.1`)
   - `CORS_ALLOWED_ORIGINS` (e.g. `http://localhost:5173`)
   - `SQLITE_PATH` (local SQLite path, default `db.sqlite3`)
   - `DATABASE_URL` (Postgres connection string when hosted; overrides `SQLITE_PATH`)

   For `seed_demo` (all 6 required; passwords must be 12–128 characters with no whitespace):
   - `EVAL_ADMIN_USERNAME` / `EVAL_ADMIN_PASSWORD`
   - `EVAL_AUDITOR_USERNAME` / `EVAL_AUDITOR_PASSWORD`
   - `EVAL_TECHNICIAN_USERNAME` / `EVAL_TECHNICIAN_PASSWORD`

## Run & Test (Local)

Run migrations **before** `seed_demo` (`seed_demo` fails without `migrate`, without all 6 `EVAL_*` variables, and without `DJANGO_SECRET_KEY` when `DJANGO_DEBUG` is unset/false):

```powershell
python manage.py migrate --noinput
python manage.py seed_demo
python manage.py test
python manage.py runserver
```

These setup steps match `evaluation.json` (`DJANGO_DEBUG="true"`, `LOGIN_THROTTLE_RATE="1000/min"`, `seed_demo` in `setup_commands` after the evaluator runs `migrate --noinput`, readiness at `/health/`).

## Endpoints

- `GET /health/` — Unauthenticated health check (`{"status": "ok"}`).
- `GET /api/schema/` — OpenAPI 3 schema.
- `GET /api/docs/` — Swagger UI OpenAPI documentation.

## Deployment

Hosted deployment uses `DJANGO_DEBUG=false`.

### Environment Variables

Set these environment variables in your hosting provider (never commit real secrets):

| Variable | Required | Description | Example / Placeholder |
| --- | --- | --- | --- |
| `DJANGO_SECRET_KEY` | Yes (when `DJANGO_DEBUG=false`) | Django cryptographic signing key | `replace-with-long-random-secret` |
| `DJANGO_DEBUG` | No (default `false`) | Must be `false` in hosted deployment (`true` only locally) | `false` |
| `DJANGO_ALLOWED_HOSTS` | Yes in prod | Comma-separated allowed hostnames | `wms-api-v9qu.onrender.com` |
| `CORS_ALLOWED_ORIGINS` | Yes in prod | Comma-separated frontend origins | `https://wms-ui-olive.vercel.app` |
| `CSRF_TRUSTED_ORIGINS` | Optional | Comma-separated trusted origins for CSRF | `https://wms-ui-olive.vercel.app` |
| `DATABASE_URL` | Yes in prod | Postgres connection URL (Neon `sslmode=require` supported) | `postgres://user:pass@host/db?sslmode=require` |
| `DATABASE_SSL_REQUIRE` | Optional | Force SSL for Postgres connections | `true` |
| `DJANGO_SECURE_SSL_REDIRECT` | Optional (default `false`) | Redirect HTTP to HTTPS and enable secure cookies behind proxy | `true` |
| `DJANGO_SECURE_COOKIES` | Optional | Independently enable `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE` | `true` |
| `DJANGO_SECURE_HSTS_SECONDS` | Optional (default `0`) | `Strict-Transport-Security` max-age in seconds when `DJANGO_DEBUG=false` | `0` |
| `LOGIN_THROTTLE_RATE` | Optional (default `10/min`) | DRF scoped rate limit for `POST /api/auth/login/` | `10/min` |
| `EVAL_ADMIN_USERNAME` | For `seed_demo` | Initial admin username | `admin` |
| `EVAL_ADMIN_PASSWORD` | For `seed_demo` | Initial admin password (12–128 chars, no whitespace) | `replace-with-strong-password` |
| `EVAL_AUDITOR_USERNAME` | For `seed_demo` | Initial auditor username | `auditor` |
| `EVAL_AUDITOR_PASSWORD` | For `seed_demo` | Initial auditor password (12–128 chars, no whitespace) | `replace-with-strong-password` |
| `EVAL_TECHNICIAN_USERNAME` | For `seed_demo` | Initial technician username | `technician` |
| `EVAL_TECHNICIAN_PASSWORD` | For `seed_demo` | Initial technician password (12–128 chars, no whitespace) | `replace-with-strong-password` |

### Build & Start Commands

Build command:

```bash
pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate --noinput
```

Start command (also defined in `Procfile`):

```bash
gunicorn wms.wsgi
```

### Seeding the Hosted Database

Run migrations **first**, then run `seed_demo` using the `EVAL_*` environment variables:

```bash
python manage.py migrate --noinput
python manage.py seed_demo
```

## Verification Record

- **Local:** 41 backend tests ran `OK` with 1 skipped (the Postgres concurrency test). 21 frontend tests passed.
- **Clean clone (local SQLite, using the existing virtualenv, so `pip install` was not tested):** after `migrate`, `seed_demo` succeeded with temporary `EVAL_*` values, and `/health/` returned `ok`.
- **Hosted (Neon Postgres), checked manually:** `load`, `unload`, `location_occupied`, `pallet_number_in_use`, `barcode_in_use`, `transfer_point_not_storage`, `location_empty`.
- **Hosted UI, checked manually:** all three roles (`admin`, `auditor`, `technician`).

## Known limitations

- **Public API docs:** `/api/schema/` and `/api/docs/` are unauthenticated (`AllowAny`).
- **Default `/admin/` path:** Django admin is mounted at the default `/admin/` URL.
- **In-memory per-process throttling:** `POST /api/auth/login/` uses DRF `ScopedRateThrottle` backed by Django's default in-memory cache (`LocMemCache`), which is per-process and not shared across multiple workers. `NUM_PROXIES` is also left unset (`None`) rather than guessing the reverse-proxy hop count, so client IP identification from `X-Forwarded-For` depends on the hosting proxy stripping or normalizing client-supplied headers.
- **Not verified:** Real Postgres concurrency and the `IntegrityError` fallback path are not verified.
