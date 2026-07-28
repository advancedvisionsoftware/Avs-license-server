# Phase 2.0 — Desktop Configuration Synchronization Architecture

## Overview

The AVS Shield Desktop application synchronizes its configuration from the backend.
The backend (`avs-license-server`) is the single source of truth. The desktop app
is a read-only consumer — it downloads, caches, validates, and applies configuration.

This document describes the architecture for implementing configuration
synchronization in the **`avs-desktop-app`** repository.

**No changes are required to `avs-license-server` or `avs-customer-portal`.**

---

## Existing Backend API

The backend already exposes:

```
GET /api/customer/configuration
Authorization: Bearer <JWT>
```

Response shape (see `app/customer/configuration_schemas.py`):

```json
{
  "version": 3,
  "updated_at": "2025-07-28T17:30:00Z",
  "checksum": "a1b2c3d4...(SHA-256 hex, 64 chars)",
  "maintenance_scheduler": {
    "schedules": [...]
  },
  "application_preferences": {
    "theme": "dark",
    "language": "en",
    "timezone": "America/New_York",
    "country": "US",
    "update_channel": "stable"
  },
  "notification_preferences": {
    "marketing_email_consent": true,
    "marketing_sms_consent": false,
    "channels": {...}
  },
  "capabilities": {
    "available": [...],
    "locked": [...],
    "upcoming": [...]
  },
  "ai_settings": {"status": "not_implemented"},
  "cleaning_preferences": {"status": "not_implemented"},
  "privacy_settings": {"status": "not_implemented"},
  "browser_cleaning_preferences": {"status": "not_implemented"},
  "startup_optimization": {"status": "not_implemented"}
}
```

**Versioning:** `version` increments on every configuration change.
**Checksum:** SHA-256 hash of the config JSON — efficient comparison without
downloading the full payload.

---

## Synchronization Flow

```
Desktop starts
       │
       ▼
User authenticated (JWT from backend)
       │
       ▼
GET /api/customer/configuration
       │
       ▼
Compare version with cached version
       │
       ├── Same version → Use cached config, skip apply
       │
       └── Different version
              │
              ▼
       Compare checksum
              │
              ├── Same checksum → Version counter drift, no real change
              │
              └── Different checksum
                     │
                     ▼
              Download full config
                     │
                     ▼
              Validate (schema check)
                     │
                     ▼
              Cache locally
                     │
                     ▼
              Apply to modules
                     │
                     ▼
              Emit "Configuration Updated" event
```

---

## Components to Implement (in `avs-desktop-app`)

### 1. Configuration Sync Service

**Responsibility:** Download, compare, and detect changes.

```
ConfigurationSyncService
├── fetch_configuration() → GET /api/customer/configuration
├── compare_version(local, remote) → bool (changed?)
├── compare_checksum(local, remote) → bool (changed?)
├── sync() → full sync cycle
└── last_sync_result → SyncResult
```

**SyncResult:**
```typescript
interface SyncResult {
  status: "success" | "no_change" | "failed" | "offline";
  version: number;
  checksum: string;
  previous_version: number | null;
  timestamp: string;  // ISO 8601
  error?: string;
}
```

### 2. Configuration Cache

**Responsibility:** Persist configuration locally for offline use.

**Storage location:** `%LOCALAPPDATA%\AVS Shield\config\cache.json`

**Cache structure:**
```json
{
  "version": 3,
  "checksum": "a1b2c3d4...",
  "last_sync": "2025-07-28T17:35:00Z",
  "sync_status": "success",
  "config": { ...full configuration object... }
}
```

**Fallback chain:**
1. Cached configuration (if available)
2. Default configuration (hardcoded in desktop app)

### 3. Configuration Manager

**Responsibility:** Centralized access point for all desktop modules.

```
ConfigurationManager
├── get_config() → current configuration
├── get_section(name) → specific section (e.g. "maintenance_scheduler")
├── get_capability(id) → CapabilityInfo | null
├── can_use(capability_id) → bool
├── on(event, callback) → subscribe to events
└── sync() → trigger sync via ConfigurationSyncService
```

**Rule:** Desktop modules NEVER call APIs directly. They request
configuration from `ConfigurationManager`.

### 4. Module Event System

**Events:**

| Event | Payload | Description |
|-------|---------|-------------|
| `configuration_loaded` | `Config` | Fired when config is loaded from cache at startup |
| `configuration_updated` | `{old, new}` | Fired when a new config is downloaded and applied |
| `sync_started` | `{}` | Fired when sync cycle begins |
| `sync_successful` | `SyncResult` | Fired when sync completes successfully |
| `sync_failed` | `{error, timestamp}` | Fired when sync fails (network error, auth error, etc.) |
| `offline_mode` | `{using_cache}` | Fired when backend is unreachable |
| `version_changed` | `{old, new}` | Fired when version number differs |
| `checksum_changed` | `{old, new}` | Fired when checksum differs |

**Implementation:** Simple event emitter pattern. Modules subscribe to
relevant events and react accordingly.

### 5. Module Integration Points

Each module receives configuration through `ConfigurationManager`:

| Module | Config Section | What It Receives |
|--------|---------------|------------------|
| Maintenance Scheduler | `maintenance_scheduler.schedules` | List of schedules to execute |
| Notifications | `notification_preferences` | Channel opt-ins, marketing consents |
| Application Preferences | `application_preferences` | Theme, language, timezone, update channel |
| Capabilities | `capabilities` | Available/locked features for UI gating |
| AI Settings (future) | `ai_settings` | Currently placeholder, will contain AI config |
| Browser Settings (future) | `browser_cleaning_preferences` | Currently placeholder |
| Privacy Settings (future) | `privacy_settings` | Currently placeholder |

**Modules should:**
1. Subscribe to `configuration_updated` event
2. Read their section from the new config
3. Apply changes internally
4. Never write configuration back to the backend

---

## Offline Support

```
Desktop starts
    │
    ▼
Try GET /api/customer/configuration
    │
    ├── Success → Compare, cache, apply
    │
    └── Failure (network/auth error)
           │
           ▼
    Emit "offline_mode" event
           │
           ▼
    Load from cache
           │
           ├── Cache exists → Use cached config
           │
           └── No cache → Use default config
                   │
                   ▼
             Desktop continues working
```

**Key principle:** The desktop must never block or crash if the backend
is unavailable. It always falls back to cached or default configuration.

---

## Conflict Handling

- **Newest backend configuration always wins.**
- Desktop is read-only — it never modifies backend configuration.
- If the user changes settings locally (e.g. theme), those changes are
  persisted to the backend via the customer portal, which triggers a
  version increment. The desktop picks up the change on next sync.

---

## Logging

All sync events should be logged:

| Log Entry | Level | When |
|-----------|-------|------|
| `Sync started` | INFO | Sync cycle begins |
| `Sync successful: v={version}` | INFO | Sync completes with changes |
| `Sync no change: v={version}` | DEBUG | Sync completes, no changes |
| `Sync failed: {error}` | ERROR | Sync fails (network, auth, validation) |
| `Version changed: {old} → {new}` | INFO | Version number differs |
| `Checksum changed` | INFO | Checksum differs (real content change) |
| `Configuration applied` | INFO | New config applied to modules |
| `Offline mode: using cache` | WARN | Backend unreachable, using cache |
| `Offline mode: using defaults` | WARN | Backend unreachable, no cache |

---

## Future: Sync Status Reporting

Once the desktop sync is operational, add a backend endpoint:

```
POST /api/customer/configuration/sync-status
Authorization: Bearer <JWT>

{
  "device_id": "uuid",
  "last_sync_at": "2025-07-28T17:35:00Z",
  "sync_status": "success",
  "config_version": 3,
  "checksum": "a1b2c3d4...",
  "error": null
}
```

This allows the customer portal and admin to show device sync health.
**Not implemented in this phase.**

---

## Testing Plan (for `avs-desktop-app`)

| Test Category | What to Test |
|--------------|---------------|
| Unit tests | Sync service methods (fetch, compare, cache read/write) |
| Offline tests | Backend unavailable → cache fallback → default fallback |
| Version comparison | Same version (skip), different version (download) |
| Checksum tests | Same checksum (skip), different checksum (apply) |
| Cache tests | Write cache, read cache, corrupt cache handling |
| Event tests | Events fired on sync, update, failure, offline |
| Regression tests | Existing desktop functionality unaffected |

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                    avs-desktop-app                               │
│                                                                  │
│  ┌──────────────────┐  ┌──────────────────┐  ┌───────────────┐ │
│  │ Maintenance      │  │ Notifications    │  │ AI Engine     │ │
│  │ Scheduler Engine │  │ Module           │  │ (future)      │ │
│  └────────┬─────────┘  └────────┬─────────┘  └───────┬───────┘ │
│           │                     │                    │         │
│           │   subscribe to      │   subscribe to     │         │
│           │   config events     │   config events    │         │
│           ▼                     ▼                    ▼         │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │                  ConfigurationManager                    │  │
│  │  get_config() / get_section() / can_use() / on(event)   │  │
│  └──────────────────────────┬───────────────────────────────┘  │
│                             │                                   │
│  ┌──────────────────────────▼───────────────────────────────┐  │
│  │              ConfigurationSyncService                     │  │
│  │  fetch() / compare_version() / compare_checksum()        │  │
│  └──────────────┬──────────────────────┬────────────────────┘  │
│                 │                      │                        │
│  ┌──────────────▼───────┐  ┌──────────▼──────────────────────┐ │
│  │ Configuration Cache  │  │ HTTP Client (GET /configuration)│ │
│  │ cache.json           │  │ Authorization: Bearer <JWT>     │ │
│  └──────────────────────┘  └──────────────┬──────────────────┘ │
│                                            │                    │
└────────────────────────────────────────────┼────────────────────┘
                                             │
                                             │ HTTPS
                                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                   avs-license-server                             │
│                                                                  │
│  GET /api/customer/configuration                                │
│  → ConfigurationService aggregates:                             │
│    • Maintenance schedules                                      │
│    • Application preferences                                    │
│    • Notification preferences                                   │
│    • Capabilities (from subscription plan)                      │
│    • Placeholder sections (future modules)                      │
│  → Returns versioned, checksummed config                        │
└─────────────────────────────────────────────────────────────────┘
```

---

## Confirmation

- **`avs-license-server`: No code changes required.** The `GET /api/customer/configuration`
  endpoint already returns the full versioned configuration with checksum.
- **`avs-customer-portal`: No code changes required.** The portal is the web UI
  for account management and is independent of desktop sync.
- **All implementation happens in `avs-desktop-app`** when we switch to that
  repository.
