# IITB Warehouse Management System (WMS)

Django 5 + Django REST Framework backend for the 5x5 grid Warehouse Management System.

## Setup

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
   - `DJANGO_SECRET_KEY` (required when `DJANGO_DEBUG` is false)
   - `DJANGO_DEBUG` (`true`/`false`, default `false`)
   - `DJANGO_ALLOWED_HOSTS` (comma-separated, default `localhost,127.0.0.1`)
   - `CORS_ALLOWED_ORIGINS` (comma-separated)
   - `SQLITE_PATH` (local SQLite path, default `db.sqlite3`)
   - `DATABASE_URL` (Postgres connection string when hosted; overrides `SQLITE_PATH`)

   For `seed_demo` (all 6 required; passwords must be 12–128 characters with no whitespace):
   - `EVAL_ADMIN_USERNAME` / `EVAL_ADMIN_PASSWORD`
   - `EVAL_AUDITOR_USERNAME` / `EVAL_AUDITOR_PASSWORD`
   - `EVAL_TECHNICIAN_USERNAME` / `EVAL_TECHNICIAN_PASSWORD`

## Run & Test

```powershell
python manage.py migrate --noinput
python manage.py seed_demo
python manage.py test
python manage.py runserver
```

## Endpoints

- `GET /health/` — Unauthenticated health check (`{"status": "ok"}`).

