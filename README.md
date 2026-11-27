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
- `GET /api/docs/` — Swagger UI OpenAPI documentation.

## Deployment

### Environment Variables

Set these environment variables in your hosting provider (never commit real secrets):

| Variable | Required | Description | Example / Placeholder |
| --- | --- | --- | --- |
| `DJANGO_SECRET_KEY` | Yes (when `DJANGO_DEBUG=false`) | Django cryptographic signing key | `replace-with-long-random-secret` |
| `DJANGO_DEBUG` | No (default `false`) | Enable debug mode (`true` / `false`) | `false` |
| `DJANGO_ALLOWED_HOSTS` | Yes in prod | Comma-separated allowed hostnames | `api.example.com` |
| `CORS_ALLOWED_ORIGINS` | Yes in prod | Comma-separated frontend origins | `https://app.example.com` |
| `CSRF_TRUSTED_ORIGINS` | Optional | Comma-separated trusted origins for CSRF | `https://app.example.com` |
| `DATABASE_URL` | Yes in prod | Postgres connection URL (Neon `sslmode=require` supported) | `postgres://user:pass@host/db?sslmode=require` |
| `DATABASE_SSL_REQUIRE` | Optional | Force SSL for Postgres connections | `true` |
| `DJANGO_SECURE_SSL_REDIRECT` | Optional (default `false`) | Redirect HTTP to HTTPS and enable secure cookies behind proxy | `true` |
| `DJANGO_SECURE_COOKIES` | Optional | Independently enable `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE` | `true` |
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


