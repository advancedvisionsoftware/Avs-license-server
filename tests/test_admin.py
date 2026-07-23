"""Tests for the Admin Portal.

Covers: admin login, search, license update, device removal,
audit search, dashboard, and auth protection.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.activation import Activation
from app.models.audit_log import AuditLog
from app.models.device import Device
from app.models.license import License
from app.models.license_plan import LicensePlan
from app.models.user import User


# ── Helpers ─────────────────────────────────────────────────


def _seed_data(session: Session) -> tuple[User, LicensePlan, License, Device]:
    """Seed a user, plan, license, and device into the database."""
    user = User(email="admin-test@example.com", first_name="Admin", last_name="Tester")
    session.add(user)
    session.flush()

    plan = LicensePlan(
        name="Monthly",
        duration_days=30,
        max_devices=2,
        is_active=True,
    )
    session.add(plan)
    session.flush()

    now = datetime.now(timezone.utc)
    lic = License(
        license_key="AVS-ADMIN-0001",
        user_id=user.id,
        plan_id=plan.id,
        status="active",
        activation_date=now - timedelta(days=10),
        expiry_date=now + timedelta(days=20),
        grace_expiry=now + timedelta(days=27),
    )
    session.add(lic)
    session.flush()

    device = Device(
        license_id=lic.id,
        device_fingerprint="fp-admin-001",
        device_name="Test PC",
        windows_version="Windows 11",
        app_version="1.0.0",
        activated_at=now - timedelta(days=10),
        last_seen=now,
        status="active",
    )
    session.add(device)
    session.flush()

    activation = Activation(
        license_id=lic.id,
        device_id=device.id,
        status="active",
    )
    session.add(activation)

    # Add an audit log entry
    log = AuditLog(
        action="license.activate.success",
        entity_type="license",
        entity_id=str(lic.id),
        description="License activated",
        license_id=lic.id,
        device_id=device.id,
        metadata_={},
    )
    session.add(log)
    session.commit()

    return user, plan, lic, device


def _login(client: TestClient) -> None:
    """Log in as admin via the login form."""
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=False,
    )


# ── Auth ────────────────────────────────────────────────────


class TestAdminAuth:
    def test_login_page_accessible(self, api_client: TestClient) -> None:
        response = api_client.get("/admin/login")
        assert response.status_code == 200
        assert "AVS Admin" in response.text

    def test_login_success(self, api_client: TestClient) -> None:
        response = api_client.post(
            "/admin/login",
            data={"username": "admin", "password": "admin123"},
            follow_redirects=False,
        )
        assert response.status_code == 302
        assert response.headers["location"] == "/admin/"

    def test_login_invalid_credentials(self, api_client: TestClient) -> None:
        response = api_client.post(
            "/admin/login",
            data={"username": "wrong", "password": "wrong"},
            follow_redirects=False,
        )
        assert response.status_code == 401
        assert "Invalid credentials" in response.text

    def test_unauthenticated_api_returns_401(self, api_client: TestClient) -> None:
        response = api_client.get("/admin/api/dashboard")
        assert response.status_code == 401

    def test_unauthenticated_page_redirects(self, api_client: TestClient) -> None:
        response = api_client.get("/admin/", follow_redirects=False)
        assert response.status_code == 302
        assert response.headers["location"] == "/admin/login"

    def test_logout(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.post("/admin/logout", follow_redirects=False)
        assert response.status_code == 302
        assert response.headers["location"] == "/admin/login"

        # After logout, API should return 401
        response = api_client.get("/admin/api/dashboard")
        assert response.status_code == 401


# ── Dashboard ───────────────────────────────────────────────


class TestDashboard:
    def test_dashboard_stats(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/dashboard")
        assert response.status_code == 200
        data = response.json()
        assert data["total_users"] == 1
        assert data["total_licenses"] == 1
        assert data["active_licenses"] == 1
        assert data["expired_licenses"] == 0
        assert data["revoked_licenses"] == 0
        assert data["devices_activated"] == 1
        assert len(data["recent_activations"]) >= 1
        assert len(data["recent_audit_events"]) >= 1

    def test_dashboard_page(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.get("/admin/")
        assert response.status_code == 200
        assert "Dashboard" in response.text
        assert "Executive Dashboard" in response.text


# ── Customer Search ─────────────────────────────────────────


class TestAdminSearch:
    def test_search_by_email(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/search?q=admin-test@example.com")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["email"] == "admin-test@example.com"
        assert len(data[0]["licenses"]) == 1
        assert data[0]["licenses"][0]["license_key"] == "AVS-ADMIN-0001"

    def test_search_by_license_key(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/search?q=AVS-ADMIN-0001")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["email"] == "admin-test@example.com"

    def test_search_by_license_id(self, db_session: Session, api_client: TestClient) -> None:
        _, _, lic, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.get(f"/admin/api/search?q={lic.id}")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["email"] == "admin-test@example.com"

    def test_search_no_results(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/search?q=nonexistent@example.com")
        assert response.status_code == 200
        assert response.json() == []

    def test_search_empty_query(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.get("/admin/api/search?q=")
        assert response.status_code == 200
        assert response.json() == []

    def test_search_page(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.get("/admin/search")
        assert response.status_code == 200
        assert "Customer Search" in response.text


# ── License Management ──────────────────────────────────────


class TestLicenseManagement:
    def test_get_license_detail(self, db_session: Session, api_client: TestClient) -> None:
        _, _, lic, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.get(f"/admin/api/licenses/{lic.id}")
        assert response.status_code == 200
        data = response.json()
        assert data["license_key"] == "AVS-ADMIN-0001"
        assert data["status"] == "active"
        assert data["plan_name"] == "Monthly"
        assert data["user"]["email"] == "admin-test@example.com"
        assert len(data["devices"]) == 1

    def test_revoke_license(self, db_session: Session, api_client: TestClient) -> None:
        _, _, lic, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.put(
            f"/admin/api/licenses/{lic.id}/status",
            data={"status": "revoked"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "revoked"

    def test_restore_license(self, db_session: Session, api_client: TestClient) -> None:
        _, _, lic, _ = _seed_data(db_session)
        _login(api_client)
        # Revoke first
        api_client.put(f"/admin/api/licenses/{lic.id}/status", data={"status": "revoked"})
        # Restore
        response = api_client.put(
            f"/admin/api/licenses/{lic.id}/status",
            data={"status": "active"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "active"

    def test_extend_expiry(self, db_session: Session, api_client: TestClient) -> None:
        _, _, lic, _ = _seed_data(db_session)
        _login(api_client)
        new_expiry = (datetime.now(timezone.utc) + timedelta(days=60)).isoformat()
        response = api_client.put(
            f"/admin/api/licenses/{lic.id}/expiry",
            data={"expiry_date": new_expiry},
        )
        assert response.status_code == 200
        assert response.json()["success"] is True

    def test_change_plan(self, db_session: Session, api_client: TestClient) -> None:
        _, plan, lic, _ = _seed_data(db_session)
        # Create a second plan
        plan2 = LicensePlan(name="Annual", duration_days=365, max_devices=3, is_active=True)
        db_session.add(plan2)
        db_session.commit()
        _login(api_client)
        response = api_client.put(
            f"/admin/api/licenses/{lic.id}/plan",
            data={"plan_id": plan2.id},
        )
        assert response.status_code == 200
        assert response.json()["plan_name"] == "Annual"

    def test_reset_device_count(self, db_session: Session, api_client: TestClient) -> None:
        _, _, lic, device = _seed_data(db_session)
        _login(api_client)
        response = api_client.post(f"/admin/api/licenses/{lic.id}/reset-devices")
        assert response.status_code == 200
        assert response.json()["deactivated_devices"] == 1

        # Verify device is now inactive
        db_session.expire_all()
        updated_device = db_session.get(Device, device.id)
        assert updated_device.status == "inactive"

    def test_generate_license(self, db_session: Session, api_client: TestClient) -> None:
        _, plan, _, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.post(
            "/admin/api/licenses",
            data={
                "email": "newuser@example.com",
                "first_name": "New",
                "last_name": "User",
                "plan_id": plan.id,
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["license_key"].startswith("AVS-")
        assert data["email"] == "newuser@example.com"
        assert data["plan_name"] == "Monthly"
        assert data["status"] == "inactive"

    def test_generate_license_existing_user(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, _, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.post(
            "/admin/api/licenses",
            data={
                "email": user.email,
                "first_name": "Updated",
                "last_name": "Name",
                "plan_id": plan.id,
            },
        )
        assert response.status_code == 201
        assert response.json()["user_id"] == user.id

    def test_license_detail_page(self, db_session: Session, api_client: TestClient) -> None:
        _, _, lic, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.get(f"/admin/licenses/{lic.id}")
        assert response.status_code == 200
        assert "License Detail" in response.text

    def test_license_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.get("/admin/api/licenses/nonexistent-id")
        assert response.status_code == 404


# ── Device Management ───────────────────────────────────────


class TestDeviceManagement:
    def test_deactivate_device(self, db_session: Session, api_client: TestClient) -> None:
        _, _, lic, device = _seed_data(db_session)
        _login(api_client)
        response = api_client.delete(f"/admin/api/devices/{device.id}")
        assert response.status_code == 200
        assert response.json()["status"] == "inactive"

        # Verify in DB
        db_session.expire_all()
        updated = db_session.get(Device, device.id)
        assert updated.status == "inactive"

    def test_deactivate_device_sets_license_inactive(self, db_session: Session, api_client: TestClient) -> None:
        _, _, lic, device = _seed_data(db_session)
        _login(api_client)
        api_client.delete(f"/admin/api/devices/{device.id}")

        db_session.expire_all()
        updated_lic = db_session.get(License, lic.id)
        assert updated_lic.status == "inactive"

    def test_deactivate_device_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.delete("/admin/api/devices/nonexistent-id")
        assert response.status_code == 404


# ── Audit Viewer ────────────────────────────────────────────


class TestAuditViewer:
    def test_audit_search_all(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/audit")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 1
        assert len(data["events"]) >= 1

    def test_audit_search_by_action(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/audit?action=activate")
        assert response.status_code == 200
        data = response.json()
        assert all("activate" in e["action"] for e in data["events"])

    def test_audit_search_by_license_key(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/audit?license_key=AVS-ADMIN-0001")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 1

    def test_audit_export_csv(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/audit/export")
        assert response.status_code == 200
        assert "text/csv" in response.headers.get("content-type", "")
        assert "ID" in response.text
        assert "Timestamp" in response.text
        assert "Action" in response.text

    def test_audit_page(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.get("/admin/audit")
        assert response.status_code == 200
        assert "Audit Viewer" in response.text


# ── Plans ───────────────────────────────────────────────────


class TestPlans:
    def test_list_plans(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/plans")
        assert response.status_code == 200
        data = response.json()
        assert len(data) >= 1
        assert data[0]["name"] == "Monthly"
        assert "edition" in data[0]
        assert "description" in data[0]

    def test_create_plan(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.post(
            "/admin/api/plans",
            data={
                "name": "Annual",
                "edition": "Pro",
                "duration_days": "365",
                "max_devices": "3",
                "is_active": "true",
                "description": "Annual subscription",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["name"] == "Annual"
        assert data["edition"] == "Pro"
        assert data["duration_days"] == 365
        assert data["max_devices"] == 3
        assert data["is_active"] is True
        assert data["description"] == "Annual subscription"

    def test_create_plan_lifetime(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.post(
            "/admin/api/plans",
            data={
                "name": "Lifetime",
                "edition": "Enterprise",
                "duration_days": "0",
                "max_devices": "5",
                "is_active": "true",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["duration_days"] is None

    def test_create_plan_duplicate_name(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.post(
            "/admin/api/plans",
            data={
                "name": "Monthly",
                "duration_days": "30",
                "max_devices": "2",
            },
        )
        assert response.status_code == 400
        assert "already exists" in response.json()["detail"]

    def test_update_plan(self, db_session: Session, api_client: TestClient) -> None:
        _, plan, _, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.put(
            f"/admin/api/plans/{plan.id}",
            data={
                "name": "Monthly Pro",
                "edition": "Pro",
                "duration_days": "60",
                "max_devices": "5",
                "is_active": "false",
                "description": "Updated plan",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Monthly Pro"
        assert data["edition"] == "Pro"
        assert data["duration_days"] == 60
        assert data["max_devices"] == 5
        assert data["is_active"] is False
        assert data["description"] == "Updated plan"

    def test_update_plan_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.put(
            "/admin/api/plans/9999",
            data={"name": "Nonexistent"},
        )
        assert response.status_code == 404

    def test_update_plan_duplicate_name(self, db_session: Session, api_client: TestClient) -> None:
        _, plan, _, _ = _seed_data(db_session)
        plan2 = LicensePlan(name="Annual", duration_days=365, max_devices=3, is_active=True)
        db_session.add(plan2)
        db_session.commit()
        _login(api_client)
        response = api_client.put(
            f"/admin/api/plans/{plan.id}",
            data={"name": "Annual"},
        )
        assert response.status_code == 400
        assert "already exists" in response.json()["detail"]

    def test_delete_plan_no_licenses(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        free_plan = LicensePlan(name="Free", duration_days=0, max_devices=1, is_active=True)
        db_session.add(free_plan)
        db_session.commit()
        _login(api_client)
        response = api_client.delete(f"/admin/api/plans/{free_plan.id}")
        assert response.status_code == 200
        assert response.json()["success"] is True

    def test_delete_plan_with_licenses(self, db_session: Session, api_client: TestClient) -> None:
        _, plan, _, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.delete(f"/admin/api/plans/{plan.id}")
        assert response.status_code == 409
        assert "license" in response.json()["detail"].lower()

    def test_delete_plan_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.delete("/admin/api/plans/9999")
        assert response.status_code == 404

    def test_plans_page(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.get("/admin/plans")
        assert response.status_code == 200
        assert "Plans" in response.text
        assert "Create Plan" in response.text


# ── License Tester ──────────────────────────────────────────


class TestLicenseTester:
    """Integration tests for the One-Click License Tester.

    Tests cover: activate→validate, activate→refresh, activate→deactivate,
    validate before activation, validate after deactivation, invalid fingerprint,
    wrong license, expired license, revoked license, full cycle, error response
    structure, and modal HTML elements.
    """

    def _create_test_license(self, db_session: Session, *, status: str = "inactive", expired: bool = False) -> tuple[User, LicensePlan, License]:
        """Helper: create a fresh license for testing."""
        user = User(email="tester@example.com", first_name="Test", last_name="User")
        db_session.add(user)
        db_session.flush()
        plan = LicensePlan(name="TestPlan", duration_days=365, max_devices=3, is_active=True)
        db_session.add(plan)
        db_session.flush()
        now = datetime.now(timezone.utc)
        if expired:
            expiry = now - timedelta(days=10)
            grace = now - timedelta(days=3)  # grace also expired
        else:
            expiry = now + timedelta(days=365)
            grace = expiry + timedelta(days=7)
        lic = License(
            license_key="AVS-TEST-0001",
            user_id=user.id,
            plan_id=plan.id,
            status=status,
            expiry_date=expiry,
            grace_expiry=grace,
        )
        db_session.add(lic)
        db_session.commit()
        return user, plan, lic

    def test_modal_loads_license_detail(self, db_session: Session, api_client: TestClient) -> None:
        """Admin license detail endpoint returns all fields needed for auto-fill."""
        _, _, lic, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.get(f"/admin/api/licenses/{lic.id}")
        assert response.status_code == 200
        data = response.json()
        assert data["license_key"] == "AVS-ADMIN-0001"
        assert data["user"]["email"] == "admin-test@example.com"
        assert data["plan_name"] == "Monthly"
        assert data["status"] == "active"
        assert data["max_devices"] == 2
        assert "devices" in data

    def test_activate_then_validate(self, db_session: Session, api_client: TestClient) -> None:
        """After activation, validate with the same fingerprint succeeds."""
        user, plan, lic = self._create_test_license(db_session)
        fingerprint = "PC-A8F92B71"

        r = api_client.post("/api/licenses/activate", json={
            "email": "tester@example.com",
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
            "device_name": "My Windows PC",
            "app_version": "1.0.0",
            "windows_version": "Windows 11",
        })
        assert r.status_code == 200
        assert r.json()["activation_success"] is True

        r = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
        })
        assert r.status_code == 200
        data = r.json()
        assert data["valid"] is True
        assert data["status"] == "active"
        assert data["edition"] == "TestPlan"

    def test_activate_then_refresh(self, db_session: Session, api_client: TestClient) -> None:
        """After activation, refresh with the same fingerprint succeeds."""
        user, plan, lic = self._create_test_license(db_session)
        fingerprint = "PC-B7C12D34"

        r = api_client.post("/api/licenses/activate", json={
            "email": "tester@example.com",
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
            "device_name": "My Windows PC",
            "app_version": "1.0.0",
            "windows_version": "Windows 11",
        })
        assert r.status_code == 200

        r = api_client.post("/api/licenses/refresh", json={
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
        })
        assert r.status_code == 200
        data = r.json()
        assert data["license_status"] == "active"
        assert data["active_devices"] == 1
        assert data["remaining_devices"] == 2

    def test_activate_then_deactivate(self, db_session: Session, api_client: TestClient) -> None:
        """After activation, deactivate with the same fingerprint succeeds."""
        user, plan, lic = self._create_test_license(db_session)
        fingerprint = "PC-C5D98E76"

        r = api_client.post("/api/licenses/activate", json={
            "email": "tester@example.com",
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
            "device_name": "My Windows PC",
            "app_version": "1.0.0",
            "windows_version": "Windows 11",
        })
        assert r.status_code == 200

        r = api_client.post("/api/licenses/deactivate", json={
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
        })
        assert r.status_code == 200
        data = r.json()
        assert data["success"] is True
        assert "deactivated" in data["message"].lower()

    def test_validate_before_activation(self, db_session: Session, api_client: TestClient) -> None:
        """Validate with a fingerprint that hasn't been activated returns 403."""
        user, plan, lic = self._create_test_license(db_session)
        r = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": "PC-NOT-ACTIVATED",
        })
        assert r.status_code == 403
        data = r.json()
        detail = data["detail"]
        if isinstance(detail, dict):
            assert detail["error_code"] == "WRONG_DEVICE"
            assert "not registered" in detail["detail"].lower()
        else:
            assert "not registered" in detail.lower() or "wrong" in detail.lower()

    def test_validate_after_deactivation(self, db_session: Session, api_client: TestClient) -> None:
        """After deactivation, validate returns 403 (device no longer registered)."""
        user, plan, lic = self._create_test_license(db_session)
        fingerprint = "PC-D4E56F12"

        api_client.post("/api/licenses/activate", json={
            "email": "tester@example.com",
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
            "device_name": "My Windows PC",
            "app_version": "1.0.0",
            "windows_version": "Windows 11",
        })
        api_client.post("/api/licenses/deactivate", json={
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
        })
        r = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
        })
        # After deactivation, device still exists but is inactive → valid=False, not 403
        assert r.status_code == 200
        assert r.json()["valid"] is False

    def test_validate_invalid_fingerprint(self, db_session: Session, api_client: TestClient) -> None:
        """Validate with a completely unknown fingerprint returns 403."""
        _, _, lic, _ = _seed_data(db_session)
        r = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-ADMIN-0001",
            "device_fingerprint": "UNKNOWN-DEVICE-XYZ",
        })
        assert r.status_code == 403
        data = r.json()
        detail = data["detail"]
        if isinstance(detail, dict):
            assert detail["error_code"] == "WRONG_DEVICE"
        else:
            assert "not registered" in detail.lower() or "wrong" in detail.lower()

    def test_validate_wrong_license_key(self, db_session: Session, api_client: TestClient) -> None:
        """Validate with a non-existent license key returns 404."""
        r = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-DOES-NOT-EXIST",
            "device_fingerprint": "ANY-DEVICE",
        })
        assert r.status_code == 404
        data = r.json()
        detail = data["detail"]
        if isinstance(detail, dict):
            assert detail["error_code"] == "LICENSE_NOT_FOUND"
            assert "not found" in detail["detail"].lower()
        else:
            assert "not found" in detail.lower()

    def test_validate_expired_license(self, db_session: Session, api_client: TestClient) -> None:
        """Validate on an expired license returns 403 with LICENSE_EXPIRED."""
        user, plan, lic = self._create_test_license(db_session, status="active", expired=True)
        fingerprint = "PC-EXPIRED-001"

        # Set activation_date so activate_license doesn't recompute expiry
        lic.activation_date = datetime.now(timezone.utc) - timedelta(days=15)
        db_session.commit()

        # Manually add a device (activation API would reject expired license)
        device = Device(
            license_id=lic.id,
            device_fingerprint=fingerprint,
            device_name="My Windows PC",
            windows_version="Windows 11",
            app_version="1.0.0",
            activated_at=datetime.now(timezone.utc) - timedelta(days=15),
            last_seen=datetime.now(timezone.utc) - timedelta(days=15),
            status="active",
        )
        db_session.add(device)
        db_session.flush()
        activation = Activation(license_id=lic.id, device_id=device.id, status="active")
        db_session.add(activation)
        db_session.commit()

        r = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
        })
        assert r.status_code == 403
        data = r.json()
        detail = data["detail"]
        if isinstance(detail, dict):
            assert detail["error_code"] == "LICENSE_EXPIRED"
            assert "expired" in detail["detail"].lower()
        else:
            assert "expired" in detail.lower()

    def test_validate_revoked_license(self, db_session: Session, api_client: TestClient) -> None:
        """Validate on a revoked license returns 403 with LICENSE_REVOKED."""
        user, plan, lic = self._create_test_license(db_session, status="active")
        fingerprint = "PC-REVOKED-001"

        # Activate first (while status is active)
        api_client.post("/api/licenses/activate", json={
            "email": "tester@example.com",
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
            "device_name": "My Windows PC",
            "app_version": "1.0.0",
            "windows_version": "Windows 11",
        })

        # Now revoke the license
        lic.status = "revoked"
        db_session.commit()

        r = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": fingerprint,
        })
        assert r.status_code == 403
        data = r.json()
        detail = data["detail"]
        if isinstance(detail, dict):
            assert detail["error_code"] == "LICENSE_REVOKED"
            assert "revoked" in detail["detail"].lower()
        else:
            assert "revoked" in detail.lower()

    def test_max_devices_reached(self, db_session: Session, api_client: TestClient) -> None:
        """Activating beyond max_devices returns 409."""
        _, plan, lic, device = _seed_data(db_session)
        device2 = Device(
            license_id=lic.id,
            device_fingerprint="fp-admin-002",
            device_name="Second PC",
            windows_version="Windows 10",
            app_version="1.0.0",
            activated_at=datetime.now(timezone.utc),
            last_seen=datetime.now(timezone.utc),
            status="active",
        )
        db_session.add(device2)
        db_session.flush()
        activation2 = Activation(license_id=lic.id, device_id=device2.id, status="active")
        db_session.add(activation2)
        db_session.commit()
        r = api_client.post("/api/licenses/activate", json={
            "email": "admin-test@example.com",
            "license_key": "AVS-ADMIN-0001",
            "device_fingerprint": "TEST-PC-OVERFLOW",
            "device_name": "Third PC",
            "app_version": "1.0.0",
            "windows_version": "Windows 11",
        })
        assert r.status_code == 409

    def test_full_cycle(self, db_session: Session, api_client: TestClient) -> None:
        """Full cycle: activate → validate → refresh → deactivate → validate fails."""
        user = User(email="cycle@example.com", first_name="Cyc", last_name="Test")
        db_session.add(user)
        db_session.flush()
        plan = LicensePlan(name="CyclePlan", duration_days=365, max_devices=3, is_active=True)
        db_session.add(plan)
        db_session.flush()
        now = datetime.now(timezone.utc)
        lic = License(
            license_key="AVS-CYCLE-0001",
            user_id=user.id,
            plan_id=plan.id,
            status="inactive",
            expiry_date=now + timedelta(days=365),
            grace_expiry=now + timedelta(days=372),
        )
        db_session.add(lic)
        db_session.commit()

        fp = "PC-FULLCYCLE-01"

        r = api_client.post("/api/licenses/activate", json={
            "email": "cycle@example.com",
            "license_key": "AVS-CYCLE-0001",
            "device_fingerprint": fp,
            "device_name": "My Windows PC",
            "app_version": "1.0.0",
            "windows_version": "Windows 11",
        })
        assert r.status_code == 200
        assert r.json()["activation_success"] is True

        r = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-CYCLE-0001",
            "device_fingerprint": fp,
        })
        assert r.status_code == 200
        assert r.json()["valid"] is True

        r = api_client.post("/api/licenses/refresh", json={
            "license_key": "AVS-CYCLE-0001",
            "device_fingerprint": fp,
        })
        assert r.status_code == 200
        assert r.json()["active_devices"] == 1

        r = api_client.post("/api/licenses/deactivate", json={
            "license_key": "AVS-CYCLE-0001",
            "device_fingerprint": fp,
        })
        assert r.status_code == 200
        assert r.json()["success"] is True

        r = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-CYCLE-0001",
            "device_fingerprint": fp,
        })
        # After deactivation, device still exists but is inactive → valid=False
        assert r.status_code == 200
        assert r.json()["valid"] is False

    def test_error_response_has_detail(self, db_session: Session, api_client: TestClient) -> None:
        """Error responses from validate include detail (string or dict)."""
        _, _, lic, _ = _seed_data(db_session)
        r = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-ADMIN-0001",
            "device_fingerprint": "NEVER-REGISTERED",
        })
        assert r.status_code == 403
        data = r.json()
        assert "detail" in data

    def test_audit_history_loaded(self, db_session: Session, api_client: TestClient) -> None:
        """Audit endpoint returns events for a license key."""
        _, _, lic, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/audit?license_key=AVS-ADMIN-0001&limit=20")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 1
        assert len(data["events"]) >= 1

    def test_device_history_loaded(self, db_session: Session, api_client: TestClient) -> None:
        """License detail includes devices list."""
        _, _, lic, device = _seed_data(db_session)
        _login(api_client)
        response = api_client.get(f"/admin/api/licenses/{lic.id}")
        assert response.status_code == 200
        data = response.json()
        assert len(data["devices"]) == 1
        assert data["devices"][0]["device_fingerprint"] == "fp-admin-001"

    def test_licenses_page_has_test_modal(self, api_client: TestClient) -> None:
        """Licenses page HTML includes the Test License modal and all functions."""
        _login(api_client)
        response = api_client.get("/admin/licenses")
        assert response.status_code == 200
        assert "testModal" in response.text
        assert "License Tester" in response.text
        assert 'data-action="test"' in response.text
        assert 'data-action="copy"' in response.text
        assert "generateRandomFingerprint" in response.text
        assert "testActivate" in response.text
        assert "testValidate" in response.text
        assert "testRefresh" in response.text
        assert "testDeactivate" in response.text

    def test_licenses_page_has_debug_panel(self, api_client: TestClient) -> None:
        """Licenses page HTML includes the Debug/Connection panel."""
        _login(api_client)
        response = api_client.get("/admin/licenses")
        assert response.status_code == 200
        assert "debugPanel" in response.text
        assert "Debug Panel" in response.text
        assert "debugToggle" in response.text
        assert "testApiCall" in response.text
        assert "extractError" in response.text
        assert "displayTestError" in response.text
        assert "logDebug" in response.text


# ── Customer Management ─────────────────────────────────────


class TestCustomerManagement:
    """Tests for the Customer Management feature."""

    def test_list_customers_empty(self, api_client: TestClient) -> None:
        """List customers returns empty when no users exist."""
        _login(api_client)
        r = api_client.get("/admin/api/customers")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 0
        assert data["customers"] == []

    def test_list_customers_with_data(self, db_session: Session, api_client: TestClient) -> None:
        """List customers returns seeded user with correct stats."""
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/customers")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["customers"][0]["email"] == "admin-test@example.com"
        assert data["customers"][0]["license_count"] == 1
        assert data["customers"][0]["active_licenses"] == 1
        assert data["customers"][0]["active_devices"] == 1

    def test_list_customers_search(self, db_session: Session, api_client: TestClient) -> None:
        """Search filters customers by email/name."""
        user, _, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/customers?search=admin-test")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["customers"][0]["email"] == "admin-test@example.com"

        r = api_client.get("/admin/api/customers?search=nonexistent")
        assert r.status_code == 200
        assert r.json()["total"] == 0

    def test_list_customers_search_by_name(self, db_session: Session, api_client: TestClient) -> None:
        """Search filters customers by first/last name."""
        user, _, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/customers?search=Admin")
        assert r.status_code == 200
        assert r.json()["total"] == 1

    def test_create_customer(self, db_session: Session, api_client: TestClient) -> None:
        """Create a new customer via API."""
        _login(api_client)
        r = api_client.post("/admin/api/customers", data={
            "email": "newcustomer@example.com",
            "first_name": "New",
            "last_name": "Customer",
            "notes": "Test note",
        })
        assert r.status_code == 201
        data = r.json()
        assert data["email"] == "newcustomer@example.com"
        assert data["first_name"] == "New"
        assert data["last_name"] == "Customer"
        assert data["notes"] == "Test note"
        assert "id" in data

    def test_create_customer_duplicate_email(self, db_session: Session, api_client: TestClient) -> None:
        """Creating a customer with existing email returns 400."""
        user, _, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.post("/admin/api/customers", data={
            "email": "admin-test@example.com",
            "first_name": "Dup",
            "last_name": "User",
        })
        assert r.status_code == 400
        assert "already exists" in r.json()["detail"].lower()

    def test_update_customer(self, db_session: Session, api_client: TestClient) -> None:
        """Update customer name and notes."""
        user, _, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.put(f"/admin/api/customers/{user.id}", data={
            "first_name": "Updated",
            "last_name": "Name",
            "notes": "Updated notes",
        })
        assert r.status_code == 200
        data = r.json()
        assert data["first_name"] == "Updated"
        assert data["last_name"] == "Name"
        assert data["notes"] == "Updated notes"

    def test_update_customer_email(self, db_session: Session, api_client: TestClient) -> None:
        """Update customer email."""
        user, _, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.put(f"/admin/api/customers/{user.id}", data={
            "email": "newemail@example.com",
        })
        assert r.status_code == 200
        assert r.json()["email"] == "newemail@example.com"

    def test_update_customer_email_taken(self, db_session: Session, api_client: TestClient) -> None:
        """Updating to an email already in use returns 400."""
        user1, _, _, _ = _seed_data(db_session)
        user2 = User(email="other@example.com", first_name="Other", last_name="User")
        db_session.add(user2)
        db_session.commit()
        _login(api_client)
        r = api_client.put(f"/admin/api/customers/{user1.id}", data={
            "email": "other@example.com",
        })
        assert r.status_code == 400
        assert "already in use" in r.json()["detail"].lower()

    def test_update_customer_not_found(self, api_client: TestClient) -> None:
        """Updating non-existent customer returns 404."""
        _login(api_client)
        r = api_client.put("/admin/api/customers/99999", data={
            "first_name": "Nope",
        })
        assert r.status_code == 404

    def test_delete_customer_no_licenses(self, db_session: Session, api_client: TestClient) -> None:
        """Delete a customer with no licenses succeeds."""
        user = User(email="delete-me@example.com", first_name="Delete", last_name="Me")
        db_session.add(user)
        db_session.commit()
        _login(api_client)
        r = api_client.delete(f"/admin/api/customers/{user.id}")
        assert r.status_code == 200
        assert "deleted" in r.json()["message"].lower()

    def test_delete_customer_with_inactive_licenses(self, db_session: Session, api_client: TestClient) -> None:
        """Delete a customer with only inactive/expired licenses succeeds."""
        user = User(email="inactive-lic@example.com", first_name="Inactive", last_name="Lic")
        db_session.add(user)
        db_session.flush()
        plan = LicensePlan(name="TestPlan", duration_days=30, max_devices=1, is_active=True)
        db_session.add(plan)
        db_session.flush()
        lic = License(
            license_key="AVS-INACTIVE-001",
            user_id=user.id,
            plan_id=plan.id,
            status="inactive",
        )
        db_session.add(lic)
        db_session.commit()
        _login(api_client)
        r = api_client.delete(f"/admin/api/customers/{user.id}")
        assert r.status_code == 200

    def test_delete_customer_with_active_licenses(self, db_session: Session, api_client: TestClient) -> None:
        """Delete a customer with active licenses returns 409."""
        user, _, lic, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.delete(f"/admin/api/customers/{user.id}")
        assert r.status_code == 409
        assert "active license" in r.json()["detail"].lower()

    def test_delete_customer_not_found(self, api_client: TestClient) -> None:
        """Deleting non-existent customer returns 404."""
        _login(api_client)
        r = api_client.delete("/admin/api/customers/99999")
        assert r.status_code == 404

    def test_get_customer_profile(self, db_session: Session, api_client: TestClient) -> None:
        """Get customer profile returns full info with licenses and devices."""
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get(f"/admin/api/customers/{user.id}")
        assert r.status_code == 200
        data = r.json()
        assert data["email"] == "admin-test@example.com"
        assert data["first_name"] == "Admin"
        assert data["total_licenses"] == 1
        assert data["active_licenses"] == 1
        assert data["total_active_devices"] == 1
        assert len(data["licenses"]) == 1
        assert data["licenses"][0]["license_key"] == "AVS-ADMIN-0001"
        assert len(data["licenses"][0]["devices"]) == 1
        assert data["licenses"][0]["devices"][0]["device_fingerprint"] == "fp-admin-001"

    def test_get_customer_profile_not_found(self, api_client: TestClient) -> None:
        """Get profile for non-existent customer returns 404."""
        _login(api_client)
        r = api_client.get("/admin/api/customers/99999")
        assert r.status_code == 404

    def test_get_customer_profile_with_notes(self, db_session: Session, api_client: TestClient) -> None:
        """Profile includes notes field."""
        user = User(email="notes@example.com", first_name="Notes", last_name="Test", notes="Important customer")
        db_session.add(user)
        db_session.commit()
        _login(api_client)
        r = api_client.get(f"/admin/api/customers/{user.id}")
        assert r.status_code == 200
        assert r.json()["notes"] == "Important customer"

    def test_customers_page_html(self, api_client: TestClient) -> None:
        """Customers page renders with required elements."""
        _login(api_client)
        r = api_client.get("/admin/customers")
        assert r.status_code == 200
        assert "customers.html" not in r.text  # template name shouldn't appear
        assert "Customers" in r.text
        assert "customersTable" in r.text
        assert "customerModal" in r.text
        assert "loadCustomers" in r.text
        assert "openCreate" in r.text
        assert "openEdit" in r.text
        assert "deleteCustomer" in r.text
        assert "submitCustomer" in r.text

    def test_customer_profile_page_html(self, db_session: Session, api_client: TestClient) -> None:
        """Customer profile page renders with required elements."""
        user, _, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.get(f"/admin/customers/{user.id}")
        assert r.status_code == 200
        assert "profileContainer" in r.text
        assert "loadProfile" in r.text
        assert "renderProfile" in r.text
        assert "editCustomerModal" in r.text
        assert "openEdit" in r.text
        assert "deleteCustomer" in r.text

    def test_customers_page_requires_auth(self, api_client: TestClient) -> None:
        """Customers page redirects when not authenticated."""
        r = api_client.get("/admin/customers", follow_redirects=False)
        assert r.status_code == 302

    def test_customer_profile_page_requires_auth(self, api_client: TestClient) -> None:
        """Customer profile page redirects when not authenticated."""
        r = api_client.get("/admin/customers/1", follow_redirects=False)
        assert r.status_code == 302

    def test_api_customers_requires_auth(self, api_client: TestClient) -> None:
        """Customer API endpoints require authentication."""
        assert api_client.get("/admin/api/customers").status_code == 401
        assert api_client.post("/admin/api/customers", data={"email": "t@t.com", "first_name": "T", "last_name": "U"}).status_code == 401
        assert api_client.get("/admin/api/customers/1").status_code == 401
        assert api_client.put("/admin/api/customers/1", data={"first_name": "T"}).status_code == 401
        assert api_client.delete("/admin/api/customers/1").status_code == 401

    def test_customers_link_in_sidebar(self, api_client: TestClient) -> None:
        """Sidebar contains link to customers page."""
        _login(api_client)
        r = api_client.get("/admin/")
        assert r.status_code == 200
        assert 'href="/admin/customers"' in r.text
        assert "bi-people" in r.text

    def test_create_customer_no_notes(self, db_session: Session, api_client: TestClient) -> None:
        """Creating a customer without notes works."""
        _login(api_client)
        r = api_client.post("/admin/api/customers", data={
            "email": "nonotes@example.com",
            "first_name": "No",
            "last_name": "Notes",
        })
        assert r.status_code == 201
        assert r.json()["notes"] is None

    def test_list_customers_pagination(self, db_session: Session, api_client: TestClient) -> None:
        """Pagination returns correct subset of customers."""
        for i in range(5):
            db_session.add(User(email=f"page{i}@example.com", first_name=f"Page{i}", last_name="Test"))
        db_session.commit()
        _login(api_client)
        r = api_client.get("/admin/api/customers?limit=2&offset=0")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 5
        assert len(data["customers"]) == 2

        r = api_client.get("/admin/api/customers?limit=2&offset=2")
        assert len(r.json()["customers"]) == 2


# ── Customer Management: Enhanced Features ───────────────────


class TestCustomerDashboard:
    """Tests for customer dashboard stats endpoint."""

    def test_dashboard_stats_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/customers/dashboard")
        assert r.status_code == 200
        data = r.json()
        assert data["total_customers"] == 0
        assert data["active_customers"] == 0
        assert data["suspended_customers"] == 0
        assert data["new_this_month"] == 0

    def test_dashboard_stats_with_data(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/customers/dashboard")
        assert r.status_code == 200
        data = r.json()
        assert data["total_customers"] == 1
        assert data["active_customers"] == 1
        assert data["customers_with_active_licenses"] == 1

    def test_dashboard_stats_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/customers/dashboard").status_code == 401


class TestCustomerFilters:
    """Tests for customer list filtering and sorting."""

    def test_filter_by_status(self, db_session: Session, api_client: TestClient) -> None:
        u1 = User(email="active@example.com", first_name="Active", last_name="User", status="active")
        u2 = User(email="suspended@example.com", first_name="Suspended", last_name="User", status="suspended")
        db_session.add_all([u1, u2])
        db_session.commit()
        _login(api_client)
        r = api_client.get("/admin/api/customers?status=suspended")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["customers"][0]["email"] == "suspended@example.com"

    def test_filter_by_country(self, db_session: Session, api_client: TestClient) -> None:
        u1 = User(email="us@example.com", first_name="US", last_name="User", country="United States")
        u2 = User(email="uk@example.com", first_name="UK", last_name="User", country="United Kingdom")
        db_session.add_all([u1, u2])
        db_session.commit()
        _login(api_client)
        r = api_client.get("/admin/api/customers?country=United+States")
        assert r.status_code == 200
        assert r.json()["total"] == 1
        assert r.json()["customers"][0]["email"] == "us@example.com"

    def test_filter_has_active_license(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        u2 = User(email="nolic@example.com", first_name="No", last_name="Lic")
        db_session.add(u2)
        db_session.commit()
        _login(api_client)
        r = api_client.get("/admin/api/customers?has_active_license=true")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["customers"][0]["email"] == "admin-test@example.com"

    def test_filter_has_active_license_false(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        u2 = User(email="nolic@example.com", first_name="No", last_name="Lic")
        db_session.add(u2)
        db_session.commit()
        _login(api_client)
        r = api_client.get("/admin/api/customers?has_active_license=false")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["customers"][0]["email"] == "nolic@example.com"

    def test_sort_by_name_asc(self, db_session: Session, api_client: TestClient) -> None:
        db_session.add_all([
            User(email="z@example.com", first_name="Zebra", last_name="Z"),
            User(email="a@example.com", first_name="Apple", last_name="A"),
        ])
        db_session.commit()
        _login(api_client)
        r = api_client.get("/admin/api/customers?sort_by=name&sort_dir=asc")
        assert r.status_code == 200
        data = r.json()
        assert data["customers"][0]["first_name"] == "Apple"

    def test_sort_by_name_desc(self, db_session: Session, api_client: TestClient) -> None:
        db_session.add_all([
            User(email="z@example.com", first_name="Zebra", last_name="Z"),
            User(email="a@example.com", first_name="Apple", last_name="A"),
        ])
        db_session.commit()
        _login(api_client)
        r = api_client.get("/admin/api/customers?sort_by=name&sort_dir=desc")
        assert r.status_code == 200
        data = r.json()
        assert data["customers"][0]["first_name"] == "Zebra"

    def test_search_by_company(self, db_session: Session, api_client: TestClient) -> None:
        u1 = User(email="co1@example.com", first_name="Co", last_name="One", company="Acme Corp")
        u2 = User(email="co2@example.com", first_name="Co", last_name="Two", company="Other Inc")
        db_session.add_all([u1, u2])
        db_session.commit()
        _login(api_client)
        r = api_client.get("/admin/api/customers?search=Acme")
        assert r.status_code == 200
        assert r.json()["total"] == 1
        assert r.json()["customers"][0]["email"] == "co1@example.com"


class TestCustomerCreateUpdateFull:
    """Tests for create/update with all new fields."""

    def test_create_customer_all_fields(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.post("/admin/api/customers", data={
            "email": "full@example.com",
            "first_name": "Full",
            "last_name": "Customer",
            "company": "Acme Corp",
            "phone": "+1234567890",
            "country": "United States",
            "address": "123 Main St",
            "city": "New York",
            "state": "NY",
            "postal_code": "10001",
            "notes": "VIP customer",
        })
        assert r.status_code == 201
        data = r.json()
        assert data["email"] == "full@example.com"
        assert data["company"] == "Acme Corp"
        assert data["phone"] == "+1234567890"
        assert data["country"] == "United States"
        assert data["address"] == "123 Main St"
        assert data["city"] == "New York"
        assert data["state"] == "NY"
        assert data["postal_code"] == "10001"
        assert data["status"] == "active"

    def test_update_customer_all_fields(self, db_session: Session, api_client: TestClient) -> None:
        user, _, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.put(f"/admin/api/customers/{user.id}", data={
            "company": "Updated Corp",
            "phone": "+9999999999",
            "country": "Canada",
            "address": "456 Oak Ave",
            "city": "Toronto",
            "state": "ON",
            "postal_code": "M5H2N2",
        })
        assert r.status_code == 200
        data = r.json()
        assert data["company"] == "Updated Corp"
        assert data["phone"] == "+9999999999"
        assert data["country"] == "Canada"
        assert data["city"] == "Toronto"


class TestCustomerStatus:
    """Tests for customer status management."""

    def test_suspend_customer(self, db_session: Session, api_client: TestClient) -> None:
        user, _, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.put(f"/admin/api/customers/{user.id}/status", data={"status": "suspended"})
        assert r.status_code == 200
        assert r.json()["status"] == "suspended"

    def test_activate_customer(self, db_session: Session, api_client: TestClient) -> None:
        user, _, _, _ = _seed_data(db_session)
        user.status = "suspended"
        db_session.commit()
        _login(api_client)
        r = api_client.put(f"/admin/api/customers/{user.id}/status", data={"status": "active"})
        assert r.status_code == 200
        assert r.json()["status"] == "active"

    def test_status_invalid_value(self, db_session: Session, api_client: TestClient) -> None:
        user, _, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.put(f"/admin/api/customers/{user.id}/status", data={"status": "banned"})
        assert r.status_code == 400

    def test_status_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.put("/admin/api/customers/99999/status", data={"status": "active"})
        assert r.status_code == 404

    def test_status_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.put("/admin/api/customers/1/status", data={"status": "active"}).status_code == 401


class TestCustomerLicensesDevices:
    """Tests for customer licenses and devices endpoints."""

    def test_get_customer_licenses(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get(f"/admin/api/customers/{user.id}/licenses")
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 1
        assert data[0]["license_key"] == "AVS-ADMIN-0001"

    def test_get_customer_licenses_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/customers/99999/licenses")
        assert r.status_code == 404

    def test_get_customer_devices(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get(f"/admin/api/customers/{user.id}/devices")
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 1
        assert data[0]["device_fingerprint"] == "fp-admin-001"

    def test_get_customer_devices_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/customers/99999/devices")
        assert r.status_code == 404

    def test_licenses_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/customers/1/licenses").status_code == 401

    def test_devices_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/customers/1/devices").status_code == 401


class TestCustomerExport:
    """Tests for CSV export."""

    def test_export_csv_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/customers/export")
        assert r.status_code == 200
        assert "text/csv" in r.headers.get("content-type", "")
        assert "attachment" in r.headers.get("content-disposition", "")

    def test_export_csv_with_data(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/customers/export")
        assert r.status_code == 200
        lines = r.text.strip().split("\n")
        assert len(lines) >= 2  # header + at least one row
        assert "email" in lines[0].lower()
        assert "admin-test@example.com" in r.text

    def test_export_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/customers/export").status_code == 401


class TestCustomerNotes:
    """Tests for customer notes CRUD."""

    def test_add_note(self, db_session: Session, api_client: TestClient) -> None:
        user, _, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.post(f"/admin/api/customers/{user.id}/notes", data={"content": "Test note"})
        assert r.status_code == 201
        data = r.json()
        assert data["content"] == "Test note"
        assert "id" in data

    def test_add_note_customer_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.post("/admin/api/customers/99999/notes", data={"content": "Test"})
        assert r.status_code == 404

    def test_update_note(self, db_session: Session, api_client: TestClient) -> None:
        from app.models.customer_note import CustomerNote
        user, _, _, _ = _seed_data(db_session)
        note = CustomerNote(customer_id=user.id, content="Original", author="admin")
        db_session.add(note)
        db_session.commit()
        _login(api_client)
        r = api_client.put(f"/admin/api/customers/notes/{note.id}", data={"content": "Updated"})
        assert r.status_code == 200
        assert r.json()["content"] == "Updated"

    def test_update_note_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.put("/admin/api/customers/notes/99999", data={"content": "X"})
        assert r.status_code == 404

    def test_delete_note(self, db_session: Session, api_client: TestClient) -> None:
        from app.models.customer_note import CustomerNote
        user, _, _, _ = _seed_data(db_session)
        note = CustomerNote(customer_id=user.id, content="To delete", author="admin")
        db_session.add(note)
        db_session.commit()
        _login(api_client)
        r = api_client.delete(f"/admin/api/customers/notes/{note.id}")
        assert r.status_code == 200
        assert r.json()["success"] is True

    def test_delete_note_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.delete("/admin/api/customers/notes/99999")
        assert r.status_code == 404

    def test_notes_require_auth(self, api_client: TestClient) -> None:
        assert api_client.post("/admin/api/customers/1/notes", data={"content": "X"}).status_code == 401
        assert api_client.put("/admin/api/customers/notes/1", data={"content": "X"}).status_code == 401
        assert api_client.delete("/admin/api/customers/notes/1").status_code == 401

    def test_notes_in_profile(self, db_session: Session, api_client: TestClient) -> None:
        from app.models.customer_note import CustomerNote
        user, _, _, _ = _seed_data(db_session)
        note = CustomerNote(customer_id=user.id, content="Profile note", author="admin")
        db_session.add(note)
        db_session.commit()
        _login(api_client)
        r = api_client.get(f"/admin/api/customers/{user.id}")
        assert r.status_code == 200
        data = r.json()
        assert "notes_list" in data
        assert len(data["notes_list"]) == 1
        assert data["notes_list"][0]["content"] == "Profile note"


class TestCustomerProfileEnhanced:
    """Tests for enhanced profile fields."""

    def test_profile_includes_new_fields(self, db_session: Session, api_client: TestClient) -> None:
        user = User(
            email="enhanced@example.com",
            first_name="Enhanced",
            last_name="Profile",
            company="Test Corp",
            phone="+1234567890",
            country="United States",
            address="123 Test St",
            city="Test City",
            state="TS",
            postal_code="12345",
        )
        db_session.add(user)
        db_session.commit()
        _login(api_client)
        r = api_client.get(f"/admin/api/customers/{user.id}")
        assert r.status_code == 200
        data = r.json()
        assert data["company"] == "Test Corp"
        assert data["phone"] == "+1234567890"
        assert data["country"] == "United States"
        assert data["address"] == "123 Test St"
        assert data["city"] == "Test City"
        assert data["state"] == "TS"
        assert data["postal_code"] == "12345"
        assert data["status"] == "active"

    def test_profile_includes_stats(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get(f"/admin/api/customers/{user.id}")
        assert r.status_code == 200
        data = r.json()
        assert "total_licenses" in data
        assert "active_licenses" in data
        assert "expired_licenses" in data
        assert "suspended_licenses" in data
        assert "total_active_devices" in data
        assert "lifetime_activations" in data


# ── Executive Dashboard ──────────────────────────────────────


class TestExecutiveDashboardSummary:
    """Tests for dashboard summary endpoint."""

    def test_summary_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/summary")
        assert r.status_code == 200
        data = r.json()
        assert data["total_customers"] == 0
        assert data["total_licenses"] == 0
        assert data["active_licenses"] == 0
        assert data["expired_licenses"] == 0
        assert data["suspended_licenses"] == 0
        assert data["total_devices"] == 0

    def test_summary_with_data(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/summary")
        assert r.status_code == 200
        data = r.json()
        assert data["total_customers"] == 1
        assert data["total_licenses"] == 1
        assert data["active_licenses"] == 1
        assert data["total_devices"] == 1

    def test_summary_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/summary").status_code == 401


class TestExecutiveDashboardActivity:
    """Tests for dashboard activity feed endpoint."""

    def test_activity_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/activity")
        assert r.status_code == 200
        data = r.json()
        assert data["activations_today"] == 0
        assert data["validations_today"] == 0
        assert data["failed_activations"] == 0

    def test_activity_with_data(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/activity")
        assert r.status_code == 200
        data = r.json()
        assert data["activations_today"] >= 1

    def test_activity_with_date_range(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/activity?date_from=2000-01-01&date_to=2000-12-31")
        assert r.status_code == 200
        data = r.json()
        assert data["activations_today"] == 0

    def test_activity_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/activity").status_code == 401


class TestExecutiveDashboardCharts:
    """Tests for dashboard charts endpoint."""

    def test_charts_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/charts")
        assert r.status_code == 200
        data = r.json()
        assert "license_growth" in data
        assert "activations_by_day" in data
        assert "plan_distribution" in data
        assert "device_distribution" in data
        assert len(data["license_growth"]) > 0

    def test_charts_with_data(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/charts?period=30d")
        assert r.status_code == 200
        data = r.json()
        assert len(data["plan_distribution"]) >= 1
        assert len(data["device_distribution"]) >= 1
        last = data["license_growth"][-1]
        assert last["count"] >= 1

    def test_charts_period_90d(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/charts?period=90d")
        assert r.status_code == 200
        data = r.json()
        assert len(data["license_growth"]) >= 90

    def test_charts_period_1y(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/charts?period=1y")
        assert r.status_code == 200
        data = r.json()
        assert len(data["license_growth"]) >= 365

    def test_charts_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/charts").status_code == 401


class TestExecutiveDashboardExpiring:
    """Tests for expiring licenses endpoint."""

    def test_expiring_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/expiring")
        assert r.status_code == 200
        assert r.json() == []

    def test_expiring_with_data(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        now = datetime.now(timezone.utc)
        lic.expiry_date = now + timedelta(days=5)
        lic.status = "active"
        db_session.commit()
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/expiring?days=7")
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 1
        assert data[0]["license_key"] == "AVS-ADMIN-0001"
        assert data[0]["days_remaining"] <= 7

    def test_expiring_not_yet_expiring(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        now = datetime.now(timezone.utc)
        lic.expiry_date = now + timedelta(days=60)
        lic.status = "active"
        db_session.commit()
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/expiring?days=30")
        assert r.status_code == 200
        assert r.json() == []

    def test_expiring_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/expiring").status_code == 401


class TestExecutiveDashboardDeviceHealth:
    """Tests for device health endpoint."""

    def test_device_health_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/device-health")
        assert r.status_code == 200
        data = r.json()
        assert data["active_24h"] == 0
        assert data["inactive_7d"] == 0
        assert data["blocked"] == 0
        assert data["duplicate_fingerprints"] == 0

    def test_device_health_with_data(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/device-health")
        assert r.status_code == 200
        data = r.json()
        assert data["active_24h"] >= 1

    def test_device_health_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/device-health").status_code == 401


class TestExecutiveDashboardSystemHealth:
    """Tests for system health endpoint."""

    def test_system_health(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/system-health")
        assert r.status_code == 200
        data = r.json()
        assert "database_status" in data
        assert "api_status" in data
        assert "version" in data
        assert "migration_version" in data
        assert "total_api_requests_today" in data
        assert "failed_requests" in data

    def test_system_health_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/system-health").status_code == 401


class TestExecutiveDashboardRecentActivity:
    """Tests for recent activity endpoint."""

    def test_recent_activity_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/recent-activity")
        assert r.status_code == 200
        assert r.json() == []

    def test_recent_activity_with_data(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/recent-activity?limit=25")
        assert r.status_code == 200
        data = r.json()
        assert len(data) >= 1
        assert "action" in data[0]
        assert "result" in data[0]
        assert "timestamp" in data[0]

    def test_recent_activity_limit(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/recent-activity?limit=5")
        assert r.status_code == 200
        assert len(r.json()) <= 5

    def test_recent_activity_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/recent-activity").status_code == 401


class TestExecutiveDashboardRecentCustomers:
    """Tests for recent customers endpoint."""

    def test_recent_customers_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/recent-customers")
        assert r.status_code == 200
        assert r.json() == []

    def test_recent_customers_with_data(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/recent-customers?limit=10")
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 1
        assert data[0]["email"] == "admin-test@example.com"
        assert data[0]["license_count"] == 1

    def test_recent_customers_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/recent-customers").status_code == 401


class TestExecutiveDashboardExport:
    """Tests for dashboard CSV export."""

    def test_export_csv(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/export")
        assert r.status_code == 200
        assert "text/csv" in r.headers.get("content-type", "")
        assert "attachment" in r.headers.get("content-disposition", "")

    def test_export_csv_with_data(self, db_session: Session, api_client: TestClient) -> None:
        user, plan, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/export")
        assert r.status_code == 200
        assert "Business Overview" in r.text
        assert "System Health" in r.text

    def test_export_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/export").status_code == 401


class TestExecutiveDashboardPage:
    """Tests for dashboard HTML page with new elements."""

    def test_dashboard_page_has_elements(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/")
        assert r.status_code == 200
        assert "Executive Dashboard" in r.text
        assert "summaryCards" in r.text
        assert "activityCards" in r.text
        assert "licenseGrowthChart" in r.text
        assert "activationsChart" in r.text
        assert "plansChart" in r.text
        assert "devicesChart" in r.text
        assert "recentActivity" in r.text
        assert "expiringLicenses" in r.text
        assert "recentCustomers" in r.text
        assert "filterButtons" in r.text
        assert "exportCsvBtn" in r.text
        assert "exportPdfBtn" in r.text

    def test_dashboard_page_requires_auth(self, api_client: TestClient) -> None:
        r = api_client.get("/admin/", follow_redirects=False)
        assert r.status_code == 302
