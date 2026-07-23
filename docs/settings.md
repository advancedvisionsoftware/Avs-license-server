# Settings Architecture

## Overview

The AVS License Server stores all configurable settings in the database using a flexible key-value model. This allows settings to be modified at runtime through the Admin Portal without restarting the server or editing configuration files.

## Database Model

Settings are stored in the `settings` table (`app/models/setting.py`):

| Column       | Type         | Description                                      |
|-------------|--------------|--------------------------------------------------|
| id          | Integer (PK) | Auto-increment primary key                        |
| category    | String(50)   | Logical grouping (general, branding, etc.)        |
| key         | String(100)  | Setting key name                                  |
| value       | Text         | Setting value (stored as string, cast on read)    |
| value_type  | String(20)   | Type hint: string, int, bool, json                |
| description | String(500)  | Human-readable description                         |
| created_at  | DateTime     | Timestamp                                         |
| updated_at  | DateTime     | Timestamp (auto-updated on change)                |

A unique index on `(category, key)` prevents duplicate settings.

## Categories

| Category           | Purpose                                              |
|-------------------|------------------------------------------------------|
| general           | Company name, website, support contact info          |
| branding          | Logo, favicon, portal name, footer, copyright        |
| license_defaults  | Trial days, activation limit, grace period, intervals |
| product_defaults  | Default release channel, architecture, update behavior|
| update            | Channel toggles, update check interval, force upgrade |
| email             | SMTP host, port, credentials, TLS/SSL                |
| storage           | Backend selection (local/S3/R2/Azure/GCS) + config   |
| security          | Session timeout, password policy, 2FA, CORS, rate limit|
| logging           | Log level, retention, rotation, max size             |
| backup            | Backup configuration (jobs not yet implemented)      |
| feature_flags     | Enable/disable future AVS products                   |

## Seeding

Default settings are defined in `SETTING_DEFAULTS` in `app/admin/service.py`. The `seed_settings()` function is called automatically on every settings read — it inserts any missing defaults idempotently. No manual seeding step is required.

## API Endpoints

### Admin (requires authentication)

| Method | Path                              | Description                        |
|--------|----------------------------------|------------------------------------|
| GET    | `/admin/api/settings`            | Get all settings grouped by category |
| GET    | `/admin/api/settings/{category}` | Get settings for one category      |
| PUT    | `/admin/api/settings/{category}` | Update settings in a category      |
| POST   | `/admin/api/settings/storage/test` | Test storage connection          |
| POST   | `/admin/api/settings/email/test` | Test email configuration           |

### Public (no authentication — for desktop applications)

| Method | Path                       | Description                              |
|--------|---------------------------|------------------------------------------|
| GET    | `/api/settings/branding`  | Branding + company info for desktop apps  |
| GET    | `/api/settings/defaults`  | License, product, update defaults         |
| GET    | `/api/settings/features`  | Feature flags (enabled AVS products)      |

## Adding New Settings

1. Add the key to `SETTING_DEFAULTS` in `app/admin/service.py` under the appropriate category:
   ```python
   "general": {
       "new_setting": ("default_value", "string", "Description of the setting"),
   }
   ```
2. The setting will be automatically seeded on next access.
3. No migration needed — the key-value model accommodates new settings without schema changes.

## Adding a New Category

1. Add the category to `SETTING_DEFAULTS`.
2. Add the category to `sectionIcons` and `sectionTitles` in `settings.html` if it should appear in the UI.
3. Add a nav button in the settings sidebar.

## Desktop Integration

Future AVS desktop applications can retrieve configuration via the public API:

```
GET /api/settings/branding   → Brand name, logo, support links
GET /api/settings/defaults   → License/product/update defaults
GET /api/settings/features   → Which AVS products are enabled
```

These endpoints require no authentication, making them suitable for client-side applications.

## Audit Trail

All settings changes are logged to the `audit_logs` table with:
- `action`: `settings.update`
- `entity_type`: `settings`
- `entity_id`: The category name
- `description`: List of changed keys
