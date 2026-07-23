# Entity Relationship Diagram

## Overview

```
┌──────────────┐       ┌──────────────────┐       ┌──────────────────┐
│    users     │       │  license_plans   │       │     licenses     │
│──────────────│       │──────────────────│       │──────────────────│
│ id (PK)      │◄──┐   │ id (PK)          │◄──┐   │ id (PK, UUID)    │
│ email        │   │   │ name             │   │   │ license_key      │
│ first_name   │   │   │ duration_days    │   │   │ user_id (FK)─────│──► users.id
│ last_name    │   │   │ max_devices      │   │   │ plan_id (FK)─────│──► license_plans.id
│ created_at   │   │   │ description      │   │   │ status           │
│ updated_at   │   │   │ is_active        │   │   │ activation_date  │
└──────────────┘   │   │ created_at       │   │   │ expiry_date      │
                   │   │ updated_at       │   │   │ grace_expiry     │
                   │   └──────────────────┘   │   │ created_at       │
                   │                          │   │ updated_at       │
                   │                          │   └────────┬─────────┘
                   │                          │            │
                   │                          │     ┌──────▼───────┐
                   │                          │     │   devices    │
                   │                          │     │──────────────│
                   │                          │     │ id (PK, UUID)│
                   │                          │     │ license_id   │──► licenses.id
                   │                          │     │ fingerprint  │
                   │                          │     │ device_name  │
                   │                          │     │ win_version  │
                   │                          │     │ app_version  │
                   │                          │     │ activated_at │
                   │                          │     │ last_seen    │
                   │                          │     │ status       │
                   │                          │     └──────┬───────┘
                   │                          │            │
                   │                          │     ┌──────▼───────┐
                   │                          │     │ activations  │
                   │                          │     │──────────────│
                   │                          │     │ id (PK, UUID)│
                   │                          │     │ license_id   │──► licenses.id
                   │                          │     │ device_id    │──► devices.id
                   │                          │     │ activated_at │
                   │                          │     │ deactivated  │
                   │                          │     │ status       │
                   │                          │     └──────────────┘
                   │                          │
                   │                          │     ┌──────────────┐
                   └──────────────────────────┼────►│  audit_logs  │
                                              │     │──────────────│
                                              │     │ id (PK)      │
                                              │     │ timestamp    │
                                              │     │ action       │
                                              │     │ entity_type  │
                                              │     │ entity_id    │
                                              │     │ description  │
                                              │     │ performed_by │──► users.id
                                              │     │ license_id   │──► licenses.id
                                              │     │ device_id    │──► devices.id
                                              │     │ metadata     │
                                              │     └──────────────┘
```

## Relationship Summary

| From           | To             | Type       | FK Column      | On Delete  |
|----------------|----------------|------------|----------------|------------|
| `users`        | `licenses`     | one-to-many| `licenses.user_id` | CASCADE   |
| `license_plans`| `licenses`     | one-to-many| `licenses.plan_id` | RESTRICT  |
| `licenses`     | `devices`      | one-to-many| `devices.license_id`| CASCADE  |
| `licenses`     | `activations`  | one-to-many| `activations.license_id`| CASCADE|
| `devices`      | `activations`  | one-to-many| `activations.device_id`| CASCADE|
| `users`        | `audit_logs`   | one-to-many| `audit_logs.performed_by`| SET NULL|
| `licenses`     | `audit_logs`   | one-to-many| `audit_logs.license_id`| SET NULL|
| `devices`      | `audit_logs`   | one-to-many| `audit_logs.device_id`| SET NULL|

## Cascade Rules

- **CASCADE**: Deleting a user removes their licenses, which removes devices and activations.
- **RESTRICT**: A license plan cannot be deleted while licenses reference it.
- **SET NULL**: Deleting a user/license/device nullifies the corresponding audit log FK (preserving the audit trail).
