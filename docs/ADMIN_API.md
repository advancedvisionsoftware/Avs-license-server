# Admin API

All Admin API endpoints are under `/admin/api/*` and require authentication via session cookie.

## Authentication

### POST /admin/login

Login and establish a session.

**Form Data:**

| Field      | Type   | Required |
|------------|--------|----------|
| `username` | string | Yes      |
| `password` | string | Yes      |

**Responses:**

| Status | Description                              |
|--------|------------------------------------------|
| 302    | Success — redirects to `/admin/`         |
| 401    | Invalid credentials — returns login page |

### POST /admin/logout

Clear the session and redirect to login.

**Response:** 302 redirect to `/admin/login`

---

## Dashboard

### GET /admin/api/dashboard

Return aggregate statistics.

**Response (200):**

```json
{
  "total_users": 5,
  "total_licenses": 12,
  "active_licenses": 8,
  "expired_licenses": 2,
  "revoked_licenses": 1,
  "inactive_licenses": 1,
  "devices_activated": 15,
  "recent_activations": [...],
  "recent_audit_events": [...]
}
```

---

## Customer Search

### GET /admin/api/search?q={query}

Search customers by email, name, license key, or license ID.

**Query Parameters:**

| Param | Type   | Required | Description           |
|-------|--------|----------|-----------------------|
| `q`   | string | No       | Search query string   |

**Response (200):**

```json
[
  {
    "user_id": 1,
    "email": "user@example.com",
    "first_name": "John",
    "last_name": "Doe",
    "created_at": "2025-01-01T00:00:00Z",
    "licenses": [
      {
        "id": "uuid...",
        "license_key": "AVS-XXXX-XXXX-XXXX",
        "status": "active",
        "plan_name": "Monthly",
        "edition": "Monthly",
        "expiry": "2025-02-01T00:00:00Z",
        "grace_expiry": "2025-02-08T00:00:00Z",
        "activation_date": "2025-01-01T00:00:00Z",
        "max_devices": 2,
        "active_devices": 1,
        "devices": [...]
      }
    ]
  }
]
```

---

## License Management

### GET /admin/api/licenses/{license_id}

Get full license detail by UUID or license key.

**Response (200):**

```json
{
  "id": "uuid...",
  "license_key": "AVS-XXXX-XXXX-XXXX",
  "status": "active",
  "plan_name": "Monthly",
  "plan_id": 2,
  "edition": "Monthly",
  "expiry": "2025-02-01T00:00:00Z",
  "grace_expiry": "2025-02-08T00:00:00Z",
  "activation_date": "2025-01-01T00:00:00Z",
  "max_devices": 2,
  "active_devices": 1,
  "user": {
    "id": 1,
    "email": "user@example.com",
    "first_name": "John",
    "last_name": "Doe"
  },
  "devices": [...]
}
```

**Errors:** 404 if license not found.

### PUT /admin/api/licenses/{license_id}/status

Change license status.

**Form Data:**

| Field    | Type   | Required | Values                          |
|----------|--------|----------|---------------------------------|
| `status` | string | Yes      | `active`, `inactive`, `revoked`, `expired` |

**Response (200):**

```json
{
  "success": true,
  "license_id": "uuid...",
  "status": "revoked"
}
```

### PUT /admin/api/licenses/{license_id}/expiry

Extend license expiry date. Grace period is auto-computed (+7 days).

**Form Data:**

| Field         | Type   | Required | Description             |
|---------------|--------|----------|-------------------------|
| `expiry_date` | string | Yes      | ISO datetime string     |

**Response (200):**

```json
{
  "success": true,
  "license_id": "uuid...",
  "expiry": "2025-03-01T00:00:00Z",
  "grace_expiry": "2025-03-08T00:00:00Z"
}
```

### PUT /admin/api/licenses/{license_id}/plan

Change the license plan.

**Form Data:**

| Field     | Type | Required | Description        |
|-----------|------|----------|--------------------|
| `plan_id` | int  | Yes      | ID of the new plan |

**Response (200):**

```json
{
  "success": true,
  "license_id": "uuid...",
  "plan_name": "Annual"
}
```

### POST /admin/api/licenses/{license_id}/reset-devices

Deactivate all active devices on the license.

**Response (200):**

```json
{
  "success": true,
  "license_id": "uuid...",
  "deactivated_devices": 2
}
```

### POST /admin/api/licenses

Generate a new license for a customer.

**Form Data:**

| Field        | Type   | Required | Description                          |
|--------------|--------|----------|--------------------------------------|
| `email`      | string | Yes      | Customer email (creates user if new) |
| `first_name` | string | Yes      | Customer first name                  |
| `last_name`  | string | Yes      | Customer last name                   |
| `plan_id`    | int    | Yes      | Plan ID for the new license          |

**Response (201):**

```json
{
  "license_id": "uuid...",
  "license_key": "AVS-XXXX-XXXX-XXXX-XXXX",
  "user_id": 1,
  "email": "user@example.com",
  "plan_name": "Monthly",
  "status": "inactive"
}
```

---

## Device Management

### DELETE /admin/api/devices/{device_id}

Deactivate a specific device.

**Response (200):**

```json
{
  "success": true,
  "device_id": "uuid...",
  "status": "inactive"
}
```

**Errors:** 404 if device not found.

---

## Audit Viewer

### GET /admin/api/audit

Search audit logs with optional filters.

**Query Parameters:**

| Param        | Type   | Description              |
|--------------|--------|--------------------------|
| `date_from`  | string | ISO date (start)         |
| `date_to`    | string | ISO date (end)           |
| `action`     | string | Action filter (partial)  |
| `customer`   | string | Customer email (partial) |
| `license_key`| string | Exact license key        |
| `limit`      | int    | Max results (default 100)|
| `offset`     | int    | Pagination offset        |

**Response (200):**

```json
{
  "events": [
    {
      "id": 1,
      "timestamp": "2025-01-01T00:00:00Z",
      "action": "license.activate.success",
      "entity_type": "license",
      "entity_id": "uuid...",
      "description": "License activated on device ...",
      "performed_by": 1,
      "license_id": "uuid...",
      "device_id": "uuid..."
    }
  ],
  "total": 42
}
```

### GET /admin/api/audit/export

Export filtered audit logs as CSV.

**Query Parameters:** Same as `/admin/api/audit`.

**Response:** CSV file download (`Content-Type: text/csv`).

---

## Plans

### GET /admin/api/plans

List all license plans.

**Response (200):**

```json
[
  {
    "id": 1,
    "name": "Free",
    "duration_days": null,
    "max_devices": 1,
    "is_active": true
  }
]
```

---

## Error Handling

All admin API endpoints return:

| Status | Description               |
|--------|---------------------------|
| 401    | Not authenticated         |
| 404    | Resource not found        |
| 422    | Validation error          |
| 500    | Internal server error     |
