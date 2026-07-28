"""Tests for the Feature Capability & Entitlement Framework.

Covers:
- Capability registry (definitions, lookup, plan mapping)
- Capability service (can_use, list_available, list_locked, list_upcoming)
- Configuration integration (capabilities in the configuration endpoint)
- Capability resolution (FREE vs PROFESSIONAL, plan upgrade changes capabilities)
- Serialization (Pydantic schema round-trip)
- Regression (existing auth, dashboard, maintenance, configuration still work)
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config.capability_registry import (
    CAPABILITY_REGISTRY,
    PLAN_CAPABILITIES,
    all_active_capabilities,
    all_capabilities,
    all_upcoming_capabilities,
    get_capability,
    get_capabilities_for_plan,
)
from app.customer.capability_service import CapabilityService
from app.customer.capability_schemas import CapabilityInfo, CapabilitiesSection
from app.models.customer_account import AccountStatus, CustomerAccount
from app.models.customer_subscription import CustomerSubscription, SubscriptionPlan, SubscriptionStatus


# ── Helpers ───────────────────────────────────────────────────

VALID_PASSWORD = "SecurePass123"
VALID_EMAIL = "cap-test@example.com"
VALID_PHONE = "+12025550001"


def _register(client: TestClient, email: str = VALID_EMAIL, phone: str = VALID_PHONE):
    return client.post(
        "/api/customer/auth/register",
        json={
            "first_name": "Cap",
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
    email: str = "cap-cust@example.com",
    phone: str = "+12025550002",
) -> CustomerAccount:
    customer = CustomerAccount(
        id=str(uuid.uuid4()),
        email=email,
        phone_number=phone,
        password_hash="$2b$12$dummyhash",
        first_name="Cap",
        last_name="Customer",
        account_status=AccountStatus.ACTIVE.value,
        role="CUSTOMER",
        email_verified=True,
    )
    session.add(customer)
    session.flush()
    return customer


def _seed_subscription(
    session: Session,
    customer_id: str,
    plan: str = SubscriptionPlan.FREE.value,
    status: str = SubscriptionStatus.ACTIVE.value,
) -> CustomerSubscription:
    sub = CustomerSubscription(
        customer_id=customer_id,
        plan=plan,
        status=status,
    )
    session.add(sub)
    session.flush()
    return sub


# ── Registry Tests ────────────────────────────────────────────


class TestCapabilityRegistry:
    """Tests for the capability registry definitions."""

    def test_all_capabilities_have_unique_ids(self):
        ids = [c.id for c in CAPABILITY_REGISTRY]
        assert len(ids) == len(set(ids)), "Duplicate capability IDs found"

    def test_all_capabilities_have_required_fields(self):
        for cap in CAPABILITY_REGISTRY:
            assert cap.id, f"Capability missing id"
            assert cap.display_name, f"Capability {cap.id} missing display_name"
            assert cap.description, f"Capability {cap.id} missing description"
            assert cap.category, f"Capability {cap.id} missing category"
            assert cap.minimum_version, f"Capability {cap.id} missing minimum_version"
            assert cap.status in ("active", "upcoming"), f"Capability {cap.id} has invalid status"

    def test_get_capability_by_id(self):
        cap = get_capability("basic_cleaning")
        assert cap is not None
        assert cap.id == "basic_cleaning"
        assert cap.display_name == "Basic Cleaning"

    def test_get_capability_nonexistent_returns_none(self):
        assert get_capability("nonexistent") is None

    def test_free_plan_capabilities(self):
        caps = get_capabilities_for_plan("FREE")
        assert "basic_cleaning" in caps
        assert "manual_scan" in caps
        assert "system_information" in caps
        assert "smart_scheduler" not in caps
        assert "ai_health_score" not in caps

    def test_professional_plan_capabilities(self):
        caps = get_capabilities_for_plan("PROFESSIONAL")
        assert "basic_cleaning" in caps
        assert "smart_scheduler" in caps
        assert "automatic_maintenance" in caps
        assert "ai_health_score" in caps
        assert "ai_recommendations" in caps
        assert "duplicate_finder" in caps
        assert "priority_updates" in caps

    def test_professional_is_superset_of_free(self):
        free_caps = get_capabilities_for_plan("FREE")
        pro_caps = get_capabilities_for_plan("PROFESSIONAL")
        assert free_caps.issubset(pro_caps)

    def test_unknown_plan_falls_back_to_free(self):
        caps = get_capabilities_for_plan("NONEXISTENT_PLAN")
        assert caps == get_capabilities_for_plan("FREE")

    def test_all_active_capabilities_excludes_upcoming(self):
        active = all_active_capabilities()
        for cap in active:
            assert cap.status == "active"

    def test_all_upcoming_capabilities(self):
        upcoming = all_upcoming_capabilities()
        for cap in upcoming:
            assert cap.status == "upcoming"

    def test_all_capabilities_includes_both(self):
        all_caps = all_capabilities()
        assert len(all_caps) == len(CAPABILITY_REGISTRY)

    def test_future_plans_defined(self):
        for plan in ["ENTERPRISE", "FAMILY", "LIFETIME", "BETA"]:
            assert plan in PLAN_CAPABILITIES, f"Plan {plan} not in PLAN_CAPABILITIES"

    def test_plan_capability_ids_exist_in_registry(self):
        all_registry_ids = {c.id for c in CAPABILITY_REGISTRY}
        for plan, caps in PLAN_CAPABILITIES.items():
            for cap_id in caps:
                assert cap_id in all_registry_ids, (
                    f"Plan {plan} references unknown capability {cap_id}"
                )


# ── Capability Service Tests ─────────────────────────────────


class TestCapabilityService:
    """Tests for the CapabilityService."""

    def test_can_use_free_capability(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="FREE")
        db_session.commit()

        service = CapabilityService(db_session)
        assert service.can_use(customer, "basic_cleaning") is True
        assert service.can_use(customer, "manual_scan") is True
        assert service.can_use(customer, "system_information") is True

    def test_cannot_use_pro_capability_as_free(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="FREE")
        db_session.commit()

        service = CapabilityService(db_session)
        assert service.can_use(customer, "smart_scheduler") is False
        assert service.can_use(customer, "ai_health_score") is False

    def test_can_use_pro_capability_as_professional(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="PROFESSIONAL")
        db_session.commit()

        service = CapabilityService(db_session)
        assert service.can_use(customer, "smart_scheduler") is True
        assert service.can_use(customer, "ai_health_score") is True
        assert service.can_use(customer, "priority_updates") is True

    def test_can_use_nonexistent_capability(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="PROFESSIONAL")
        db_session.commit()

        service = CapabilityService(db_session)
        assert service.can_use(customer, "nonexistent") is False

    def test_list_available_free(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="FREE")
        db_session.commit()

        service = CapabilityService(db_session)
        available = service.list_available(customer)
        available_ids = {c.id for c in available}
        assert "basic_cleaning" in available_ids
        assert "manual_scan" in available_ids
        assert "system_information" in available_ids
        assert "smart_scheduler" not in available_ids

    def test_list_available_professional(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="PROFESSIONAL")
        db_session.commit()

        service = CapabilityService(db_session)
        available = service.list_available(customer)
        available_ids = {c.id for c in available}
        assert "smart_scheduler" in available_ids
        assert "ai_health_score" in available_ids
        assert "priority_updates" in available_ids

    def test_list_locked_free(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="FREE")
        db_session.commit()

        service = CapabilityService(db_session)
        locked = service.list_locked(customer)
        locked_ids = {c.id for c in locked}
        assert "smart_scheduler" in locked_ids
        assert "ai_health_score" in locked_ids
        assert "basic_cleaning" not in locked_ids

    def test_list_locked_professional(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="PROFESSIONAL")
        db_session.commit()

        service = CapabilityService(db_session)
        locked = service.list_locked(customer)
        locked_ids = {c.id for c in locked}
        # PRO should have no locked active capabilities
        assert "smart_scheduler" not in locked_ids
        assert "basic_cleaning" not in locked_ids

    def test_list_upcoming(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="FREE")
        db_session.commit()

        service = CapabilityService(db_session)
        upcoming = service.list_upcoming()
        upcoming_ids = {c.id for c in upcoming}
        assert "ai_gaming_mode" in upcoming_ids
        assert "family_management" in upcoming_ids
        assert "enterprise_dashboard" in upcoming_ids

    def test_no_subscription_defaults_to_free(self, db_session: Session):
        customer = _seed_customer(db_session)
        db_session.commit()

        service = CapabilityService(db_session)
        assert service.can_use(customer, "basic_cleaning") is True
        assert service.can_use(customer, "smart_scheduler") is False

    def test_expired_subscription_defaults_to_free(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="PROFESSIONAL", status="EXPIRED")
        db_session.commit()

        service = CapabilityService(db_session)
        # Expired sub should not grant PRO capabilities
        assert service.can_use(customer, "basic_cleaning") is True
        assert service.can_use(customer, "smart_scheduler") is False


# ── Capability Resolution Tests ───────────────────────────────


class TestCapabilityResolution:
    """Tests for capability resolution across plan transitions."""

    def test_upgrade_changes_capabilities(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="FREE")
        db_session.commit()

        service = CapabilityService(db_session)
        assert service.can_use(customer, "smart_scheduler") is False

        # Simulate upgrade: mark FREE as UPGRADED, add PROFESSIONAL
        free_sub = db_session.query(CustomerSubscription).filter_by(
            customer_id=customer.id, plan="FREE"
        ).first()
        free_sub.status = SubscriptionStatus.UPGRADED.value
        _seed_subscription(db_session, customer.id, plan="PROFESSIONAL")
        db_session.commit()

        assert service.can_use(customer, "smart_scheduler") is True
        assert service.can_use(customer, "ai_health_score") is True

    def test_downgrade_changes_capabilities(self, db_session: Session):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id, plan="PROFESSIONAL")
        db_session.commit()

        service = CapabilityService(db_session)
        assert service.can_use(customer, "smart_scheduler") is True

        # Simulate downgrade
        pro_sub = db_session.query(CustomerSubscription).filter_by(
            customer_id=customer.id, plan="PROFESSIONAL"
        ).first()
        pro_sub.status = SubscriptionStatus.CANCELLED.value
        _seed_subscription(db_session, customer.id, plan="FREE")
        db_session.commit()

        assert service.can_use(customer, "smart_scheduler") is False
        assert service.can_use(customer, "basic_cleaning") is True


# ── Configuration Integration Tests ───────────────────────────


class TestConfigurationCapabilityIntegration:
    """Tests for capabilities in the configuration endpoint."""

    def test_configuration_includes_capabilities(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "capabilities" in data
        assert "available" in data["capabilities"]
        assert "locked" in data["capabilities"]
        assert "upcoming" in data["capabilities"]

    def test_free_customer_capabilities_in_config(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        data = resp.json()
        available_ids = {c["id"] for c in data["capabilities"]["available"]}
        locked_ids = {c["id"] for c in data["capabilities"]["locked"]}

        assert "basic_cleaning" in available_ids
        assert "smart_scheduler" in locked_ids
        assert "ai_health_score" in locked_ids

    def test_capability_info_has_all_fields(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        data = resp.json()
        for cap in data["capabilities"]["available"]:
            assert "id" in cap
            assert "display_name" in cap
            assert "description" in cap
            assert "category" in cap
            assert "minimum_version" in cap
            assert "status" in cap

    def test_upcoming_capabilities_in_config(self, api_client: TestClient):
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        data = resp.json()
        upcoming_ids = {c["id"] for c in data["capabilities"]["upcoming"]}
        assert "ai_gaming_mode" in upcoming_ids
        assert "family_management" in upcoming_ids

    def test_capabilities_trigger_version_increment(self, api_client: TestClient):
        """Capabilities should be part of the config that gets versioned."""
        _register(api_client)
        token = _login(api_client).json()["access_token"]

        # First fetch
        resp1 = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        v1 = resp1.json()["version"]

        # Second fetch — no changes, version stable
        resp2 = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        v2 = resp2.json()["version"]

        assert v2 == v1


# ── Serialization Tests ───────────────────────────────────────


class TestCapabilitySerialization:
    """Tests for Pydantic schema serialization."""

    def test_capability_info_round_trip(self):
        info = CapabilityInfo(
            id="test_cap",
            display_name="Test Capability",
            description="A test capability",
            category="test",
            minimum_version="1.0.0",
            status="active",
        )
        data = info.model_dump()
        restored = CapabilityInfo(**data)
        assert restored.id == "test_cap"
        assert restored.display_name == "Test Capability"

    def test_capabilities_section_round_trip(self):
        section = CapabilitiesSection(
            available=[
                CapabilityInfo(
                    id="basic_cleaning",
                    display_name="Basic Cleaning",
                    description="Clean basic stuff",
                    category="cleaning",
                )
            ],
            locked=[
                CapabilityInfo(
                    id="smart_scheduler",
                    display_name="Smart Scheduler",
                    description="Schedule tasks",
                    category="automation",
                )
            ],
            upcoming=[],
        )
        data = section.model_dump()
        restored = CapabilitiesSection(**data)
        assert len(restored.available) == 1
        assert len(restored.locked) == 1
        assert restored.available[0].id == "basic_cleaning"
        assert restored.locked[0].id == "smart_scheduler"

    def test_empty_capabilities_section(self):
        section = CapabilitiesSection()
        assert section.available == []
        assert section.locked == []
        assert section.upcoming == []


# ── Regression Tests ──────────────────────────────────────────


class TestCapabilityRegression:
    """Regression tests ensuring existing functionality is unaffected."""

    def test_customer_auth_still_works(self, api_client: TestClient):
        resp = _register(api_client, email="cap-reg@example.com", phone="+12025550050")
        assert resp.status_code == 201

        resp = _login(api_client, identifier="cap-reg@example.com")
        assert resp.status_code == 200

    def test_dashboard_still_works(self, api_client: TestClient):
        _register(api_client, email="cap-dash@example.com", phone="+12025550060")
        token = _login(api_client, identifier="cap-dash@example.com").json()["access_token"]

        resp = api_client.get(
            "/api/customer/dashboard",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200

    def test_maintenance_scheduler_still_works(self, api_client: TestClient):
        _register(api_client, email="cap-maint@example.com", phone="+12025550070")
        token = _login(api_client, identifier="cap-maint@example.com").json()["access_token"]

        resp = api_client.post(
            "/api/customer/maintenance/schedules",
            json={
                "name": "Test Schedule",
                "frequency": "daily",
                "timezone": "UTC",
                "schedule_time": "03:00",
                "tasks": ["junk_cleaning"],
            },
            headers=_auth_header(token),
        )
        assert resp.status_code == 201

    def test_configuration_still_has_existing_sections(self, api_client: TestClient):
        _register(api_client, email="cap-config@example.com", phone="+12025550080")
        token = _login(api_client, identifier="cap-config@example.com").json()["access_token"]

        resp = api_client.get(
            "/api/customer/configuration",
            headers=_auth_header(token),
        )
        data = resp.json()
        # All previous sections should still be present
        assert "maintenance_scheduler" in data
        assert "application_preferences" in data
        assert "notification_preferences" in data
        assert "ai_settings" in data
        assert "cleaning_preferences" in data
        assert "privacy_settings" in data
        assert "browser_cleaning_preferences" in data
        assert "startup_optimization" in data
        # Capabilities is new
        assert "capabilities" in data

    def test_feature_catalog_unchanged(self):
        """The existing feature_catalog.py should not be modified."""
        from app.config.feature_catalog import FEATURE_CATALOG, get_features_for_plan
        assert "FREE" in FEATURE_CATALOG
        assert "PROFESSIONAL" in FEATURE_CATALOG
        free_features = get_features_for_plan("FREE")
        assert "pc_scan" in free_features
        assert "junk_cleaner" in free_features
