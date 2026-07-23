# Role Permissions

## Overview

The AVS License Server has two distinct access levels:

1. **Customer** — interacts with the License API (`/api/licenses/*`)
2. **Administrator** — has full access to the Admin Portal (`/admin/*`)

There are no customer accounts or login. Customers use license keys and device fingerprints to activate, validate, deactivate, and refresh licenses.

## Role: Customer

### Authentication
- No login required
- Uses license key + device fingerprint + email (for activation)

### Permissions

| Endpoint                          | Method | Description              |
|-----------------------------------|--------|--------------------------|
| `/api/licenses/activate`          | POST   | Activate a license       |
| `/api/licenses/validate`          | POST   | Validate a license       |
| `/api/licenses/deactivate`        | POST   | Deactivate a device      |
| `/api/licenses/refresh`           | POST   | Refresh license info     |

### Restrictions
- Cannot view other customers' data
- Cannot manage licenses (revoke, extend, change plan)
- Cannot access the Admin Portal
- Cannot generate new licenses
- Cannot view audit logs
- Cannot manage devices directly (only via activate/deactivate flow)

---

## Role: Administrator

### Authentication
- Login via `/admin/login` with env-configured credentials
- Session-based authentication (cookie)

### Permissions

#### Dashboard
| Endpoint                    | Method | Description              |
|-----------------------------|--------|--------------------------|
| `/admin/api/dashboard`      | GET    | View aggregate stats     |

#### Customer Search
| Endpoint                    | Method | Description              |
|-----------------------------|--------|--------------------------|
| `/admin/api/search`         | GET    | Search by email/key/ID   |

#### License Management
| Endpoint                                      | Method | Description                |
|-----------------------------------------------|--------|----------------------------|
| `/admin/api/licenses/{id}`                    | GET    | View license detail        |
| `/admin/api/licenses/{id}/status`             | PUT    | Change status (activate,   |
|                                               |        | deactivate, revoke,        |
|                                               |        | restore, mark expired)     |
| `/admin/api/licenses/{id}/expiry`             | PUT    | Extend expiry date         |
| `/admin/api/licenses/{id}/plan`               | PUT    | Change plan                |
| `/admin/api/licenses/{id}/reset-devices`      | POST   | Deactivate all devices     |
| `/admin/api/licenses`                         | POST   | Generate new license       |

#### Device Management
| Endpoint                    | Method | Description              |
|-----------------------------|--------|--------------------------|
| `/admin/api/devices/{id}`   | DELETE | Deactivate a device      |

#### Audit Viewer
| Endpoint                       | Method | Description              |
|--------------------------------|--------|--------------------------|
| `/admin/api/audit`             | GET    | Search/filter audit logs |
| `/admin/api/audit/export`      | GET    | Export audit logs as CSV |

#### Plans
| Endpoint                    | Method | Description              |
|-----------------------------|--------|--------------------------|
| `/admin/api/plans`          | GET    | List all license plans   |

### Restrictions
- Cannot modify database schema
- Cannot modify migrations
- Cannot access customer license API as a customer (admin API is separate)
- All actions are logged in the audit trail

---

## Audit Trail

All admin actions are recorded in the `audit_logs` table with the following action prefixes:

| Action Prefix              | Description                          |
|----------------------------|--------------------------------------|
| `admin.license.activate`   | Admin activated a license            |
| `admin.license.deactivate` | Admin deactivated a license          |
| `admin.license.revoke`     | Admin revoked a license              |
| `admin.license.expire`     | Admin marked a license as expired    |
| `admin.license.extend`     | Admin extended a license's expiry    |
| `admin.license.change_plan`| Admin changed a license's plan       |
| `admin.license.reset_devices` | Admin reset device count          |
| `admin.license.generate`   | Admin generated a new license        |
| `admin.device.deactivate`  | Admin deactivated a device           |

---

## Security Notes

- Admin credentials are configured via environment variables (`ADMIN_USERNAME`, `ADMIN_PASSWORD`)
- Session cookies are signed with `ADMIN_SECRET_KEY`
- All admin API endpoints return 401 if not authenticated
- All admin HTML pages redirect to login if not authenticated
- No customer-facing endpoint exposes admin functionality
- Admin routes are isolated under `/admin/*` prefix
