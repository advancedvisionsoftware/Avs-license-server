"""Tests for the Customer Configuration system.

Covers:
- API endpoint (GET /api/customer/configuration)
- Configuration aggregation (maintenance schedules, app prefs, notification prefs)
- Versioning (version increments on change, stable when unchanged)
- Checksum computation and change detection
- Serialization (Pydantic schema round-trip)
- Placeholder sections (future modules present with not_implemented status)
- Backward compatibility (existing auth, dashboard, maintenance scheduler still work)
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone as dt_timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.customer.configuration_service import ConfigurationService
from app.customer.configuration_schemas import CustomerConfigurationResponse
from app.models.customer_account import AccountStatus, CustomerAccount
from app.models.customer_configuration import CustomerConfiguration
from app.models.maintenance_schedule import MaintenanceSchedule


# ── Helpers ───────────────────────────────────────────────────

VALID_PASSWORD = "SecurePass123"
VALID_EMAIL = "config-test@example.com"
VALID_PHONE = "+12025550001"


def _register(client: TestClient, email: str = VALID_EMAIL, phone: str = VALID_PHONE):
    return client.post(
        "/api/customer/auth/register",
        json={
            "first_name": "Config",
            "last_name": "Tester",
            "email": email,
            "phone_number": phone,
            "password": VALID_PASSWORD,
            "confirm_password": VALID_PASSWORD,
        },
    )


def _login(client: TestClient, identifier: str = VALID_EMAIL):
    return client.post(
        "/api/customer/auth/login",
        json={"identifier": identifier, "password": VALID_PASSWORD},
    )


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_customer(
    session: Session,
    email: str = "config-cust@example.com",
    phone: str = "+12025550002",
    theme: str | None = "dark",
    language: str | None = "en",
    timezone: str | None = "America/New_York",
    country: str | None = "US",
    notif_prefs: dict | None = None,
) -> CustomerAccount:
    customer = CustomerAccount(
        id=str(uuid.uuid4()),
        email=email,
        phone_number=phone,
        password_hash="$2b$12$dummyhash",
        first_name="Config",
        last_name="Customer",
        account_status=AccountStatus.ACTIVE.value,
        role="CUSTOMER",
        email_verified=True,
        theme_preference=theme,
        preferred_language=language,
        timezone=timezone,
        country=country,
        notification_preferences=notif_prefs or {"email": True, "push": False},
        marketing_email_consent=True,
        marketing_sms_consent=False,
    )
    session.add(customer)
    session.flush()
    return customer


def _seed_schedule(session: Session, customer_id: str, name: str = "Daily Clean") -> MaintenanceSchedule:
    schedule = MaintenanceSchedule(
        id=str(uuid.uuid4()),
        customer_id=customer_id,
        name=name,
        enabled=True,
        frequency="daily",
        timezone="UTC",
        schedule_time="03:00",
        tasks=["junk_cleaning", "temp_files"],
    )
    session.add(schedule)
    session.flush()
    return schedule


def _make_schedule_payload(**overrides) -> dict:
    payload = {
        "name": "Weekly Deep Clean",
        "frequency": "weekly",
        "timezone": "America/New_York",
        "schedule_time": "03:00",
        "day_of_week": 1,
        "tasks": ["junk_cleaning", "temp_files"],
    }
    payload.update(overrides)
    return payload


# ── API Tests ─────────────────────────────────────────────────


class TestConfigurationAPI:
    """Tests for GET /api/customer/configuration."""

    def test_get_configuration_success(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "version" in data
        assert "updated_at" in data
        assert "checksum" in data
        assert "maintenance_scheduler" in data
        assert "application_preferences" in data
        assert "notification_preferences" in data

    def test_configuration_includes_maintenance_schedules(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        # Create a schedule
        api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(),
            headers=_auth_header(token),
        )

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        schedules = data["maintenance_scheduler"]["schedules"]
        assert len(schedules) == 1
        assert schedules[0]["name"] == "Weekly Deep Clean"
        assert schedules[0]["frequency"] == "weekly"
        assert "junk_cleaning" in schedules[0]["tasks"]

    def test_configuration_includes_app_preferences(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        app_prefs = data["application_preferences"]
        assert "theme" in app_prefs
        assert "language" in app_prefs
        assert "timezone" in app_prefs
        assert "update_channel" in app_prefs

    def test_configuration_includes_notification_prefs(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        notif = data["notification_preferences"]
        assert "marketing_email_consent" in notif
        assert "marketing_sms_consent" in notif
        assert "channels" in notif

    def test_configuration_includes_placeholder_sections(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        # All placeholder sections should be present with not_implemented status
        for section in [
            "ai_settings",
            "cleaning_preferences",
            "privacy_settings",
            "browser_cleaning_preferences",
            "startup_optimization",
        ]:
            assert section in data
            assert data[section]["status"] == "not_implemented"
        # Capabilities section should be present (not a placeholder)
        assert "capabilities" in data

    def test_unauthenticated_access_denied(self, api_client: TestClient):
        resp = api_client.get("/api/customer/configuration")
        assert resp.status_code == 401


# ── Versioning Tests ──────────────────────────────────────────


class TestConfigurationVersioning:
    """Tests for version incrementing and checksum change detection."""

    def test_version_starts_at_1(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        assert resp.json()["version"] == 1

    def test_version_increments_on_schedule_change(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        # First fetch — version 1
        resp1 = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        v1 = resp1.json()["version"]
        checksum1 = resp1.json()["checksum"]

        # Create a schedule — should trigger version increment
        api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(),
            headers=_auth_header(token),
        )

        # Second fetch — version should be higher
        resp2 = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        v2 = resp2.json()["version"]
        checksum2 = resp2.json()["checksum"]

        assert v2 > v1
        assert checksum2 != checksum1

    def test_version_stable_when_no_changes(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        # First fetch
        resp1 = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        v1 = resp1.json()["version"]

        # Second fetch without any changes
        resp2 = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        v2 = resp2.json()["version"]

        assert v2 == v1

    def test_checksum_is_sha256(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        checksum = resp.json()["checksum"]
        # SHA-256 hex digest is 64 characters
        assert len(checksum) == 64
        int(checksum, 16)  # Should be valid hex


# ── Service Tests ─────────────────────────────────────────────


class TestConfigurationService:
    """Tests for the ConfigurationService layer."""

    def test_build_config_with_schedules(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_schedule(db_session, customer.id, name="Test Schedule")
        db_session.commit()

        service = ConfigurationService(db_session)
        record = service.get_configuration(customer)

        config = record.config
        assert len(config["maintenance_scheduler"]["schedules"]) == 1
        assert config["maintenance_scheduler"]["schedules"][0]["name"] == "Test Schedule"

    def test_build_config_app_preferences(self, db_session: Session):
        customer = _seed_customer(db_session, theme="dark", language="fr", timezone="Europe/Paris")
        db_session.commit()

        service = ConfigurationService(db_session)
        record = service.get_configuration(customer)

        app_prefs = record.config["application_preferences"]
        assert app_prefs["theme"] == "dark"
        assert app_prefs["language"] == "fr"
        assert app_prefs["timezone"] == "Europe/Paris"

    def test_build_config_notification_prefs(self, db_session: Session):
        notif = {"email": True, "push": True, "sms": False}
        customer = _seed_customer(db_session, notif_prefs=notif)
        db_session.commit()

        service = ConfigurationService(db_session)
        record = service.get_configuration(customer)

        notif_prefs = record.config["notification_preferences"]
        assert notif_prefs["channels"] == notif
        assert notif_prefs["marketing_email_consent"] is True
        assert notif_prefs["marketing_sms_consent"] is False

    def test_build_config_includes_placeholders(self, db_session: Session):
        customer = _seed_customer(db_session)
        db_session.commit()

        service = ConfigurationService(db_session)
        record = service.get_configuration(customer)

        for section in [
            "ai_settings",
            "cleaning_preferences",
            "privacy_settings",
            "browser_cleaning_preferences",
            "startup_optimization",
        ]:
            assert section in record.config
            assert record.config[section]["status"] == "not_implemented"
        # Capabilities section should be present
        assert "capabilities" in record.config

    def test_version_increments_on_change(self, db_session: Session):
        customer = _seed_customer(db_session)
        db_session.commit()

        service = ConfigurationService(db_session)
        record1 = service.get_configuration(customer)
        v1 = record1.version

        # Add a schedule
        _seed_schedule(db_session, customer.id)
        db_session.commit()

        record2 = service.get_configuration(customer)
        v2 = record2.version

        assert v2 > v1

    def test_checksum_changes_on_config_change(self, db_session: Session):
        customer = _seed_customer(db_session)
        db_session.commit()

        service = ConfigurationService(db_session)
        record1 = service.get_configuration(customer)
        checksum1 = record1.checksum

        # Add a schedule
        _seed_schedule(db_session, customer.id)
        db_session.commit()

        record2 = service.get_configuration(customer)
        checksum2 = record2.checksum

        assert checksum1 != checksum2

    def test_checksum_stable_when_unchanged(self, db_session: Session):
        customer = _seed_customer(db_session)
        db_session.commit()

        service = ConfigurationService(db_session)
        record1 = service.get_configuration(customer)
        checksum1 = record1.checksum

        record2 = service.get_configuration(customer)
        checksum2 = record2.checksum

        assert checksum1 == checksum2


# ── Serialization Tests ───────────────────────────────────────


class TestConfigurationSerialization:
    """Tests for Pydantic schema serialization."""

    def test_response_model_round_trip(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        data = resp.json()

        # Parse through Pydantic model
        model = CustomerConfigurationResponse(**data)
        assert model.version == data["version"]
        assert model.maintenance_scheduler is not None
        assert model.application_preferences is not None
        assert model.notification_preferences is not None

    def test_empty_schedules_serialize(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        data = resp.json()
        assert data["maintenance_scheduler"]["schedules"] == []

    def test_placeholder_sections_serialize(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        data = resp.json()
        model = CustomerConfigurationResponse(**data)
        assert model.ai_settings.status == "not_implemented"
        assert model.privacy_settings.status == "not_implemented"
        # Capabilities should be present (not a placeholder)
        assert model.capabilities is not None


# ── Backward Compatibility Tests ──────────────────────────────


class TestConfigurationBackwardCompat:
    """Regression tests ensuring existing functionality is unaffected."""

    def test_customer_auth_still_works(self, api_client: TestClient):
        resp = _register(api_client, email="bwcompat@example.com", phone="+12025550050")
        assert resp.status_code == 201

        resp = _login(api_client, identifier="bwcompat@example.com")
        assert resp.status_code == 200

    def test_dashboard_still_works(self, api_client: TestClient):
        _register(api_client, email="dash-bw@example.com", phone="+12025550060")
        token = _login(api_client, identifier="dash-bw@example.com").json()["access_token"]

        resp = api_client.get(
            "/api/customer/dashboard",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200

    def test_maintenance_scheduler_still_works(self, api_client: TestClient):
        _register(api_client, email="maint-bw@example.com", phone="+12025550070")
        token = _login(api_client, identifier="maint-bw@example.com").json()["access_token"]

        # Create
        create_resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(),
            headers=_auth_header(token),
        )
        assert create_resp.status_code == 201

        # List
        list_resp = api_client.get(
            "/api/customer/maintenance/schedules",
            headers=_auth_header(token),
        )
        assert list_resp.status_code == 200
        assert list_resp.json()["total"] == 1

    def test_configuration_model_registered(self, db_session: Session):
        from app.database.connection import Base
        assert "customer_configurations" in Base.metadata.tables

    def test_cross_customer_config_isolated(self, api_client: TestClient):
        """Each customer gets their own configuration."""
        _register(api_client, email="user1@example.com", phone="+12025550080")
        _register(api_client, email="user2@example.com", phone="+12025550081")

        token1 = _login(api_client, identifier="user1@example.com").json()["access_token"]
        token2 = _login(api_client, identifier="user2@example.com").json()["access_token"]

        # User 1 creates a schedule
        api_client.post(
            "/api/customer/maintenance/schedules",
            json=_make_schedule_payload(name="User1 Schedule"),
            headers=_auth_header(token1),
        )

        # User 1's config should have 1 schedule
        resp1 = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token1),
        )
        assert len(resp1.json()["maintenance_scheduler"]["schedules"]) == 1

        # User 2's config should have 0 schedules
        resp2 = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token2),
        )
        assert len(resp2.json()["maintenance_scheduler"]["schedules"]) == 0
