# Admin Portal

## Overview

The AVS License Server includes an internal, web-based Admin Portal for managing licenses, customers, devices, and audit logs. The portal is accessible only to authenticated administrators — no customer login, no public access.

## Access

The Admin Portal is served from the same FastAPI application at the `/admin` prefix.

| Page          | URL                    |
|---------------|------------------------|
| Login         | `/admin/login`         |
| Dashboard     | `/admin/`              |
| Customer Search | `/admin/search`      |
| License Detail | `/admin/licenses/{id}` |
| Audit Viewer  | `/admin/audit`         |

## Authentication

Authentication uses environment-configured credentials with session-based auth (Starlette `SessionMiddleware`).

### Environment Variables

| Variable             | Default                              | Description                     |
|----------------------|--------------------------------------|---------------------------------|
| `ADMIN_USERNAME`     | `admin`                              | Admin login username            |
| `ADMIN_PASSWORD`     | `admin123`                           | Admin login password            |
| `ADMIN_SECRET_KEY`   | `avs-admin-secret-change-in-production` | Session signing secret       |

> **Important**: Change `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and `ADMIN_SECRET_KEY` in production via environment variables or `.env`.

### Login Flow

1. Navigate to `/admin/login`
2. Enter username and password
3. On success, a session cookie is set and the user is redirected to `/admin/`
4. All admin API and page endpoints check the session — unauthenticated requests return 401 (API) or redirect to login (pages)
5. Logout via the sidebar button (POST `/admin/logout`)

## Features

### Dashboard

Displays aggregate statistics:
- Total Users
- Total Licenses
- Active / Expired / Revoked / Inactive Licenses
- Devices Activated
- Recent Activations (last 10)
- Recent Audit Events (last 10)

### Customer Search

Search by:
- Email
- License Key
- License ID (UUID)
- Customer name

Results show:
- Customer info (name, email)
- All licenses with plan, status, expiry, device counts
- Link to manage each license

### License Management

From the license detail page, admins can:
- **View** full license info (key, status, plan, expiry, grace, devices)
- **Activate** — set status to `active`
- **Deactivate** — set status to `inactive`
- **Revoke** — set status to `revoked`
- **Restore** — reactivate a revoked license
- **Mark Expired** — set status to `expired`
- **Extend Expiry** — set a new expiry date (grace period auto-computed)
- **Change Plan** — switch to a different license plan
- **Reset Device Count** — deactivate all active devices on the license
- **Generate New License** — create a new license for a customer (creates user if needed)

### Device Management

From the license detail page, admins can:
- View all devices (name, fingerprint, Windows version, app version, activation date, last seen, status)
- **Deactivate** individual devices

### Audit Viewer

- Search/filter by date range, action, customer email, license key
- View all audit events (timestamp, action, description, entity, performed by)
- **Export CSV** — download filtered audit logs as CSV

## UI

- Bootstrap 5 dark theme
- Responsive layout with sidebar navigation
- No animations — fast and professional
- CDN-loaded Bootstrap CSS/JS and Bootstrap Icons

## Architecture

```
app/admin/
├── __init__.py      # Package marker
├── auth.py          # Authentication helpers (verify_credentials, is_authenticated)
├── schemas.py       # Pydantic schemas for admin API responses
├── service.py       # Business logic (dashboard, search, license/device mgmt, audit)
├── routes.py        # FastAPI router (API endpoints + HTML page routes)
└── templates/
    ├── base.html          # Shared layout (sidebar, Bootstrap)
    ├── login.html         # Login form
    ├── dashboard.html     # Dashboard with stats
    ├── search.html        # Customer search + generate license
    ├── license_detail.html # License management
    └── audit.html         # Audit viewer with filters + CSV export
```

## Testing

```bash
python -m pytest tests/test_admin.py -v
```

Covers: admin login (success, invalid, logout), auth protection (API + pages), dashboard stats, customer search (by email, license key, license ID, no results), license management (view, revoke, restore, extend expiry, change plan, reset devices, generate), device management (deactivate, license auto-inactive), audit viewer (search, filter by action, filter by license key, CSV export), and plans listing.
