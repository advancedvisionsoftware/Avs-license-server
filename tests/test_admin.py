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
