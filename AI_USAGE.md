# AI Usage Log

## How AI Was Used

AI coding assistance (Antigravity) was used to:

- Draft and refine `DESIGN.md` documentation and align it with the implemented API and UI.
- Implement Django REST Framework schema annotations (`@extend_schema` on `LocationUnloadView`) and production deployment configuration (`gunicorn`, `whitenoise`, `Procfile`, environment-driven `settings.py`, `.env.example`, `README.md`).
- Scaffold and build the React + Vite + TypeScript frontend (`wms-ui`), including the `apiFetch` client with 401 token refresh, role-based routing, Operations screen, Auditor Dashboard, Admin Users screen, and Vitest + React Testing Library tests.
- Diagnose and fix intermittent test flakiness caused by positional `fetch` mocks on pages that issue mount-time API requests.

## Personal Review

> **TODO:** Fill in the specific files, behaviours, edge cases, and test/deployment checks that you personally reviewed and verified.

