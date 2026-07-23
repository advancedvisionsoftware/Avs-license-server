# License API

## Base URL

```
/api/licenses
```

## Endpoints

### POST /api/licenses/activate

Activate a license key on a specific device.

**Request Body**

| Field               | Type   | Required | Description                          |
|---------------------|--------|----------|--------------------------------------|
| `email`             | string | Yes      | Email of the license owner           |
| `license_key`       | string | Yes      | The license key to activate          |
| `device_fingerprint`| string | Yes      | Unique hardware fingerprint          |
| `device_name`       | string | No       | Human-readable device name           |
| `app_version`       | string | No       | AVS desktop app version              |
| `windows_version`   | string | No       | Windows OS version                   |

**Response (200)**

| Field                | Type      | Description                              |
|----------------------|-----------|------------------------------------------|
| `license_status`     | string    | Current status (active, inactive, etc.)  |
| `edition`            | string    | License plan name                        |
| `expiry`             | datetime  | Expiry date (null for lifetime)          |
| `grace_expiry`       | datetime  | Grace period expiry (null for lifetime)  |
| `remaining_devices`  | int       | Additional devices that can be activated |
| `activation_success` | bool      | Whether activation succeeded             |

**Error Responses**

| Status | Error Code           | Description                              |
|--------|----------------------|------------------------------------------|
| 403    | `EMAIL_MISMATCH`     | Email does not match license owner       |
| 403    | `LICENSE_REVOKED`    | License has been revoked                 |
| 403    | `LICENSE_EXPIRED`    | License has expired                      |
| 403    | `PLAN_INACTIVE`      | License plan is no longer active         |
| 403    | `WRONG_DEVICE`       | Device is bound to another license       |
| 404    | `LICENSE_NOT_FOUND`  | License key not found                    |
| 409    | `MAX_DEVICES_REACHED`| Maximum device limit reached             |

---

### POST /api/licenses/validate

Validate a license for a specific device.

**Request Body**

| Field               | Type   | Required | Description                          |
|---------------------|--------|----------|--------------------------------------|
| `license_key`       | string | Yes      | The license key to validate          |
| `device_fingerprint`| string | Yes      | Fingerprint of the device            |

**Response (200)**

| Field    | Type      | Description                              |
|----------|-----------|------------------------------------------|
| `valid`  | bool      | Whether the license is valid for device  |
| `edition`| string    | License plan name                        |
| `status` | string    | Current license status                   |
| `expiry` | datetime  | Expiry date (null for lifetime)          |
| `grace`  | datetime  | Grace period expiry (null for lifetime)  |

**Error Responses**

| Status | Error Code           | Description                              |
|--------|----------------------|------------------------------------------|
| 403    | `WRONG_DEVICE`       | Device not registered to this license    |
| 403    | `LICENSE_REVOKED`    | License has been revoked                 |
| 403    | `LICENSE_EXPIRED`    | License has expired                      |
| 404    | `LICENSE_NOT_FOUND`  | License key not found                    |

---

### POST /api/licenses/deactivate

Deactivate a specific device from a license. Only the specified device is affected.

**Request Body**

| Field               | Type   | Required | Description                          |
|---------------------|--------|----------|--------------------------------------|
| `license_key`       | string | Yes      | The license key                      |
| `device_fingerprint`| string | Yes      | Fingerprint of the device to remove  |

**Response (200)**

| Field     | Type   | Description                    |
|-----------|--------|--------------------------------|
| `success` | bool   | Whether deactivation succeeded |
| `message` | string | Human-readable result message  |

**Error Responses**

| Status | Error Code           | Description                              |
|--------|----------------------|------------------------------------------|
| 404    | `LICENSE_NOT_FOUND`  | License key not found                    |
| 404    | `DEVICE_NOT_FOUND`   | Device not found on this license         |

---

### POST /api/licenses/refresh

Return the latest license information for a device.

**Request Body**

| Field               | Type   | Required | Description                          |
|---------------------|--------|----------|--------------------------------------|
| `license_key`       | string | Yes      | The license key                      |
| `device_fingerprint`| string | Yes      | Fingerprint of the device            |

**Response (200)**

| Field                | Type      | Description                              |
|----------------------|-----------|------------------------------------------|
| `license_status`     | string    | Current status                           |
| `edition`            | string    | License plan name                        |
| `expiry`             | datetime  | Expiry date (null for lifetime)          |
| `grace_expiry`       | datetime  | Grace period expiry (null for lifetime)  |
| `max_devices`        | int       | Maximum devices allowed by plan          |
| `active_devices`     | int       | Currently active devices                 |
| `remaining_devices`  | int       | Additional devices that can be activated |

**Error Responses**

| Status | Error Code           | Description                              |
|--------|----------------------|------------------------------------------|
| 403    | `WRONG_DEVICE`       | Device not registered to this license    |
| 404    | `LICENSE_NOT_FOUND`  | License key not found                    |

---

## Audit Logging

Every request to all four endpoints creates an audit log entry in the `audit_logs` table with:

- **action**: `license.activate.success`, `license.activate.failed`, `license.activate.duplicate`, `license.validate.success`, `license.validate.failed`, `license.deactivate.success`, `license.deactivate.failed`, `license.refresh.success`, `license.refresh.failed`
- **entity_type**: `license`
- **entity_id**: License UUID (when available)
- **performed_by**: User ID (when available)
- **license_id**: License ID (when available)
- **device_id**: Device ID (when available)
- **metadata**: JSON object with request-specific details

## Validation Rules

| Rule                  | HTTP Status | Error Code             |
|-----------------------|-------------|------------------------|
| Invalid license key   | 404         | `LICENSE_NOT_FOUND`    |
| Email mismatch        | 403         | `EMAIL_MISMATCH`       |
| License revoked       | 403         | `LICENSE_REVOKED`      |
| License expired       | 403         | `LICENSE_EXPIRED`      |
| Plan inactive         | 403         | `PLAN_INACTIVE`        |
| Wrong device          | 403         | `WRONG_DEVICE`         |
| Max devices reached   | 409         | `MAX_DEVICES_REACHED`  |
| Device not found      | 404         | `DEVICE_NOT_FOUND`     |

## Activation Rules

- Maximum device count is read from the `LicensePlan.max_devices` field — **never hardcoded**.
- Duplicate activation (same device already active) returns success (idempotent).
- Grace period is 7 days after expiry.
- Lifetime plans (duration_days = NULL) have no expiry or grace period.
