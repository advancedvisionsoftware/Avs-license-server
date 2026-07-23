# Database Schema

## Overview

The AVS License Server uses PostgreSQL as its primary database, with SQLAlchemy 2.0 as the ORM and Alembic for migrations.

## Tables

### `users`

| Column        | Type           | Constraints                          |
|---------------|----------------|--------------------------------------|
| `id`          | Integer        | PK, auto-increment                   |
| `email`       | String(255)    | NOT NULL, UNIQUE, indexed            |
| `first_name`  | String(100)    | NOT NULL                             |
| `last_name`   | String(100)    | NOT NULL                             |
| `created_at`  | DateTime(TZ)   | NOT NULL, default `now()`            |
| `updated_at`  | DateTime(TZ)   | NOT NULL, default `now()`, onupdate  |

### `license_plans`

| Column          | Type         | Constraints                          |
|-----------------|--------------|--------------------------------------|
| `id`            | Integer      | PK, auto-increment                   |
| `name`          | String(50)   | NOT NULL, UNIQUE, indexed            |
| `duration_days` | Integer      | NULLable (NULL = lifetime)           |
| `max_devices`   | Integer      | NOT NULL, default 1                  |
| `description`   | Text         | NULLable                             |
| `is_active`     | Boolean      | NOT NULL, default true               |
| `created_at`    | DateTime(TZ) | NOT NULL, default `now()`            |
| `updated_at`    | DateTime(TZ) | NOT NULL, default `now()`, onupdate  |

**Supported plans:** Free, Trial, Monthly, Annual, Lifetime.

### `licenses`

| Column            | Type           | Constraints                                    |
|-------------------|----------------|------------------------------------------------|
| `id`              | UUID           | PK, default `uuid4()`                          |
| `license_key`     | String(255)    | NOT NULL, UNIQUE, indexed                      |
| `user_id`         | Integer        | FK → `users.id` (CASCADE), NOT NULL, indexed   |
| `plan_id`         | Integer        | FK → `license_plans.id` (RESTRICT), indexed    |
| `status`          | String(50)     | NOT NULL, default `inactive`, indexed          |
| `activation_date` | DateTime(TZ)   | NULLable                                       |
| `expiry_date`     | DateTime(TZ)   | NULLable                                       |
| `grace_expiry`    | DateTime(TZ)   | NULLable                                       |
| `created_at`      | DateTime(TZ)   | NOT NULL, default `now()`                      |
| `updated_at`      | DateTime(TZ)   | NOT NULL, default `now()`, onupdate            |

### `devices`

| Column               | Type           | Constraints                                    |
|----------------------|----------------|------------------------------------------------|
| `id`                 | UUID           | PK, default `uuid4()`                          |
| `license_id`         | UUID           | FK → `licenses.id` (CASCADE), NOT NULL, indexed|
| `device_fingerprint` | String(255)    | NOT NULL, UNIQUE, indexed                      |
| `device_name`        | String(255)    | NULLable                                       |
| `windows_version`    | String(100)    | NULLable                                       |
| `app_version`        | String(50)     | NULLable                                       |
| `activated_at`       | DateTime(TZ)   | NULLable                                       |
| `last_seen`          | DateTime(TZ)   | NULLable                                       |
| `status`             | String(50)     | NOT NULL, default `active`, indexed            |
| `created_at`         | DateTime(TZ)   | NOT NULL, default `now()`                      |
| `updated_at`         | DateTime(TZ)   | NOT NULL, default `now()`, onupdate            |

### `activations`

| Column            | Type           | Constraints                                    |
|-------------------|----------------|------------------------------------------------|
| `id`              | UUID           | PK, default `uuid4()`                          |
| `license_id`      | UUID           | FK → `licenses.id` (CASCADE), NOT NULL, indexed|
| `device_id`       | UUID           | FK → `devices.id` (CASCADE), NOT NULL, indexed |
| `activated_at`    | DateTime(TZ)   | NOT NULL, default `now()`                      |
| `deactivated_at`  | DateTime(TZ)   | NULLable                                       |
| `status`          | String(50)     | NOT NULL, default `active`, indexed            |
| `created_at`      | DateTime(TZ)   | NOT NULL, default `now()`                      |

### `audit_logs`

| Column         | Type           | Constraints                                       |
|----------------|----------------|---------------------------------------------------|
| `id`           | Integer        | PK, auto-increment                                |
| `timestamp`    | DateTime(TZ)   | NOT NULL, default `now()`, indexed                |
| `action`       | String(100)    | NOT NULL, indexed                                 |
| `entity_type`  | String(50)     | NULLable, indexed                                 |
| `entity_id`    | String(255)    | NULLable                                          |
| `description`  | Text           | NULLable                                          |
| `performed_by` | Integer        | FK → `users.id` (SET NULL), indexed               |
| `license_id`   | UUID           | FK → `licenses.id` (SET NULL), indexed            |
| `device_id`    | UUID           | FK → `devices.id` (SET NULL), indexed             |
| `metadata`     | JSON / JSONB   | NULLable (JSONB on PostgreSQL, JSON on SQLite)    |

## Indexes

All foreign key columns and frequently-queried fields (email, license_key, status, device_fingerprint, action, entity_type, timestamp) are indexed.
