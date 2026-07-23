# API Examples

## Activate

### Request

```bash
curl -X POST http://localhost:8000/api/licenses/activate \
  -H "Content-Type: application/json" \
  -d '{
    "email": "user@example.com",
    "license_key": "AVS-XXXX-XXXX-XXXX",
    "device_fingerprint": "a1b2c3d4e5f6",
    "device_name": "Office PC",
    "app_version": "1.0.0",
    "windows_version": "Windows 11 Pro"
  }'
```

### Success Response (200)

```json
{
  "license_status": "active",
  "edition": "Monthly",
  "expiry": "2025-02-23T10:00:00Z",
  "grace_expiry": "2025-03-02T10:00:00Z",
  "remaining_devices": 1,
  "activation_success": true
}
```

### Error Response (404)

```json
{
  "detail": {
    "detail": "License not found",
    "error_code": "LICENSE_NOT_FOUND"
  }
}
```

### Error Response (409)

```json
{
  "detail": {
    "detail": "Maximum devices reached (2)",
    "error_code": "MAX_DEVICES_REACHED"
  }
}
```

---

## Validate

### Request

```bash
curl -X POST http://localhost:8000/api/licenses/validate \
  -H "Content-Type: application/json" \
  -d '{
    "license_key": "AVS-XXXX-XXXX-XXXX",
    "device_fingerprint": "a1b2c3d4e5f6"
  }'
```

### Success Response (200)

```json
{
  "valid": true,
  "edition": "Monthly",
  "status": "active",
  "expiry": "2025-02-23T10:00:00Z",
  "grace": "2025-03-02T10:00:00Z"
}
```

### Error Response (403)

```json
{
  "detail": {
    "detail": "Device is not registered to this license",
    "error_code": "WRONG_DEVICE"
  }
}
```

---

## Deactivate

### Request

```bash
curl -X POST http://localhost:8000/api/licenses/deactivate \
  -H "Content-Type: application/json" \
  -d '{
    "license_key": "AVS-XXXX-XXXX-XXXX",
    "device_fingerprint": "a1b2c3d4e5f6"
  }'
```

### Success Response (200)

```json
{
  "success": true,
  "message": "Device deactivated successfully"
}
```

### Error Response (404)

```json
{
  "detail": {
    "detail": "Device not found on this license",
    "error_code": "DEVICE_NOT_FOUND"
  }
}
```

---

## Refresh

### Request

```bash
curl -X POST http://localhost:8000/api/licenses/refresh \
  -H "Content-Type: application/json" \
  -d '{
    "license_key": "AVS-XXXX-XXXX-XXXX",
    "device_fingerprint": "a1b2c3d4e5f6"
  }'
```

### Success Response (200)

```json
{
  "license_status": "active",
  "edition": "Monthly",
  "expiry": "2025-02-23T10:00:00Z",
  "grace_expiry": "2025-03-02T10:00:00Z",
  "max_devices": 3,
  "active_devices": 1,
  "remaining_devices": 2
}
```

---

## Lifetime Plan Example

### Activate Response

```json
{
  "license_status": "active",
  "edition": "Lifetime",
  "expiry": null,
  "grace_expiry": null,
  "remaining_devices": 2,
  "activation_success": true
}
```

---

## Health Check

### Request

```bash
curl http://localhost:8000/health
```

### Response

```json
{
  "status": "healthy",
  "database_connected": true,
  "migration_version": "0001_initial",
  "version": "1.0.0"
}
```
