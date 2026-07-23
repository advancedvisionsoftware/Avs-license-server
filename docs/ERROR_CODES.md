# Error Codes

All error responses use the following format:

```json
{
  "detail": {
    "detail": "Human-readable error message",
    "error_code": "MACHINE_READABLE_CODE"
  }
}
```

## License Errors

| Error Code             | HTTP Status | Description                                              |
|------------------------|-------------|----------------------------------------------------------|
| `LICENSE_NOT_FOUND`    | 404         | The specified license key does not exist in the database |
| `LICENSE_REVOKED`      | 403         | The license has been revoked and can no longer be used   |
| `LICENSE_EXPIRED`      | 403         | The license has expired and the grace period has ended   |
| `EMAIL_MISMATCH`       | 403         | The provided email does not match the license owner      |
| `PLAN_INACTIVE`        | 403         | The license plan is no longer active                     |
| `WRONG_DEVICE`         | 403         | The device is not registered to this license             |
| `MAX_DEVICES_REACHED`  | 409         | The maximum device limit for the plan has been reached   |
| `DEVICE_NOT_FOUND`     | 404         | The device is not found on the specified license         |

## Error Handling by Endpoint

### Activate

| Condition                  | Error Code             | Status |
|----------------------------|------------------------|--------|
| License key not found      | `LICENSE_NOT_FOUND`    | 404    |
| Email doesn't match        | `EMAIL_MISMATCH`       | 403    |
| License revoked            | `LICENSE_REVOKED`      | 403    |
| License expired            | `LICENSE_EXPIRED`      | 403    |
| Plan inactive              | `PLAN_INACTIVE`        | 403    |
| Device on another license  | `WRONG_DEVICE`         | 403    |
| Max devices reached        | `MAX_DEVICES_REACHED`  | 409    |

### Validate

| Condition                  | Error Code             | Status |
|----------------------------|------------------------|--------|
| License key not found      | `LICENSE_NOT_FOUND`    | 404    |
| Device not on license      | `WRONG_DEVICE`         | 403    |
| License revoked            | `LICENSE_REVOKED`      | 403    |
| License expired            | `LICENSE_EXPIRED`      | 403    |

### Deactivate

| Condition                  | Error Code             | Status |
|----------------------------|------------------------|--------|
| License key not found      | `LICENSE_NOT_FOUND`    | 404    |
| Device not on license      | `DEVICE_NOT_FOUND`     | 404    |

### Refresh

| Condition                  | Error Code             | Status |
|----------------------------|------------------------|--------|
| License key not found      | `LICENSE_NOT_FOUND`    | 404    |
| Device not on license      | `WRONG_DEVICE`         | 403    |

## General Errors

| Error              | HTTP Status | Description                         |
|--------------------|-------------|-------------------------------------|
| Validation error   | 422         | Request body fails Pydantic validation |
| Internal error     | 500         | Unexpected server error             |
