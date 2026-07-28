"""Tests for the Admin Portal (new entitlement-based architecture).

Covers: admin login, dashboard, search, license management, device management,
audit viewer, customer management, customer notes, and executive dashboard.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.customer_account import AccountStatus, CustomerAccount
from app.models.customer_entitlement import (
    ActivationType,
    CustomerEntitlement,
    Edition,
    EntitlementSource,
    EntitlementStatus,
)
from app.models.customer_subscription import (
    CustomerSubscription,
    SubscriptionPlan,
    SubscriptionStatus,
)
from app.models.device import Device
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.product import Product


# â”€â”€ Helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


def _seed_product(session: Session, code: str = "AVS_ADMIN_TEST") -> Product:
    product = Product(name="AVS PC Optimizer", internal_code=code, status="active")
    session.add(product)
    session.flush()
    return product


def _seed_customer(
    session: Session,
    email: str = "admin-test@example.com",
    phone: str = "+12025551234",
    status: str = AccountStatus.ACTIVE.value,
) -> CustomerAccount:
    customer = CustomerAccount(
        id=str(uuid.uuid4()),
        email=email,
        phone_number=phone,
        password_hash="$2b$12$dummyhash",
        first_name="Admin",
        last_name="Tester",
        account_status=status,
        role="CUSTOMER",
        email_verified=True,
    )
    session.add(customer)
    session.flush()
    return customer


def _seed_data(session: Session) -> tuple[CustomerAccount, EntitlementLicense, Device]:
    """Seed a customer, license, and device into the database."""
    product = _seed_product(session)
    customer = _seed_customer(session)

    sub = CustomerSubscription(
        customer_id=customer.id,
        plan=SubscriptionPlan.PROFESSIONAL.value,
        status=SubscriptionStatus.ACTIVE.value,
    )
    session.add(sub)
    session.flush()

    entitlement = CustomerEntitlement(
        customer_id=customer.id,
        product_id=product.id,
        edition=Edition.PROFESSIONAL.value,
        status=EntitlementStatus.ACTIVE.value,
        source=EntitlementSource.ADMIN.value,
        activation_type=ActivationType.LIFETIME.value,
    )
    session.add(entitlement)
    session.flush()

    now = datetime.now(timezone.utc)
    lic = EntitlementLicense(
        uuid=str(uuid.uuid4()),
        license_key="AVS-ADMIN-0001",
        customer_id=customer.id,
        entitlement_id=entitlement.id,
        product_id=product.id,
        edition=Edition.PROFESSIONAL.value,
        status=LicenseStatus.ACTIVE.value,
        activation_type=ActivationType.LIFETIME.value,
        issued_at=now,
        signature="dummy-signature",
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

    return customer, lic, device


def _login(client: TestClient) -> None:
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=False,
    )


# â”€â”€ Auth â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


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

        response = api_client.get("/admin/api/dashboard")
        assert response.status_code == 401


# â”€â”€ Dashboard â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestDashboard:
    def test_dashboard_stats(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/dashboard")
        assert response.status_code == 200
        data = response.json()
        assert "total_customers" in data or "total_users" in data

    def test_dashboard_page(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.get("/admin/")
        assert response.status_code == 200
        assert "Dashboard" in response.text
        assert "Executive Dashboard" in response.text


# â”€â”€ Customer Search â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestAdminSearch:
    def test_search_by_email(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/search?q=admin-test@example.com")
        assert response.status_code == 200
        data = response.json()
        assert len(data) >= 1
        assert data[0]["email"] == "admin-test@example.com"

    def test_search_by_name(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/search?q=Admin")
        assert response.status_code == 200
        data = response.json()
        assert len(data) >= 1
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


# â”€â”€ License Management â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestLicenseManagement:
    def test_get_license_detail(self, db_session: Session, api_client: TestClient) -> None:
        _, lic, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.get(f"/admin/api/licenses/{lic.id}")
        assert response.status_code == 200
        data = response.json()
        assert data["license_key"] == "AVS-ADMIN-0001"

    def test_revoke_license(self, db_session: Session, api_client: TestClient) -> None:
        _, lic, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.put(
            f"/admin/api/licenses/{lic.id}/status",
            data={"status": "REVOKED"},
        )
        assert response.status_code == 200

    def test_restore_license(self, db_session: Session, api_client: TestClient) -> None:
        _, lic, _ = _seed_data(db_session)
        _login(api_client)
        api_client.put(f"/admin/api/licenses/{lic.id}/status", data={"status": "REVOKED"})
        response = api_client.put(
            f"/admin/api/licenses/{lic.id}/status",
            data={"status": "ACTIVE"},
        )
        assert response.status_code == 200

    def test_extend_expiry(self, db_session: Session, api_client: TestClient) -> None:
        _, lic, _ = _seed_data(db_session)
        _login(api_client)
        new_expiry = (datetime.now(timezone.utc) + timedelta(days=60)).isoformat()
        response = api_client.put(
            f"/admin/api/licenses/{lic.id}/expiry",
            data={"expiry_date": new_expiry},
        )
        assert response.status_code == 200

    def test_reset_device_count(self, db_session: Session, api_client: TestClient) -> None:
        _, lic, device = _seed_data(db_session)
        _login(api_client)
        response = api_client.post(f"/admin/api/licenses/{lic.id}/reset-devices")
        assert response.status_code == 200

        db_session.expire_all()
        updated_device = db_session.get(Device, device.id)
        assert updated_device.status == "deactivated"

    def test_license_detail_page(self, db_session: Session, api_client: TestClient) -> None:
        _, lic, _ = _seed_data(db_session)
        _login(api_client)
        response = api_client.get(f"/admin/licenses/{lic.id}")
        assert response.status_code == 200
        assert "License Detail" in response.text

    def test_license_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.get("/admin/api/licenses/nonexistent-id")
        assert response.status_code == 404


# â”€â”€ Device Management â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestDeviceManagement:
    def test_deactivate_device(self, db_session: Session, api_client: TestClient) -> None:
        _, _, device = _seed_data(db_session)
        _login(api_client)
        response = api_client.delete(f"/admin/api/devices/{device.id}")
        assert response.status_code == 200

        db_session.expire_all()
        updated = db_session.get(Device, device.id)
        assert updated.status == "deactivated"

    def test_deactivate_device_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        response = api_client.delete("/admin/api/devices/nonexistent-id")
        assert response.status_code == 404


# â”€â”€ Audit Viewer â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestAuditViewer:
    def test_audit_search_all(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/audit")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 1
        assert len(data["items"]) >= 1

    def test_audit_search_by_action(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        response = api_client.get("/admin/api/audit?action=activate")
        assert response.status_code == 200
        data = response.json()
        assert all("activate" in e["action"] for e in data["items"])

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


# â”€â”€ Customer Management â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestCustomerManagement:
    def test_list_customers_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/customers")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 0
        assert data["customers"] == []

    def test_list_customers_with_data(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/customers")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["customers"][0]["email"] == "admin-test@example.com"

    def test_list_customers_search(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/customers?search=admin-test")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["customers"][0]["email"] == "admin-test@example.com"

        r = api_client.get("/admin/api/customers?search=nonexistent")
        assert r.status_code == 200
        assert r.json()["total"] == 0

    def test_get_customer_profile(self, db_session: Session, api_client: TestClient) -> None:
        customer, lic, device = _seed_data(db_session)
        _login(api_client)
        r = api_client.get(f"/admin/api/customers/{customer.id}")
        assert r.status_code == 200
        data = r.json()
        assert data["email"] == "admin-test@example.com"
        assert data["first_name"] == "Admin"

    def test_get_customer_profile_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/customers/nonexistent-id")
        assert r.status_code == 404

    def test_customers_page_html(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/customers")
        assert r.status_code == 200
        assert "Customers" in r.text

    def test_customer_profile_page_html(self, db_session: Session, api_client: TestClient) -> None:
        customer, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.get(f"/admin/customers/{customer.id}")
        assert r.status_code == 200
        assert "profileContainer" in r.text

    def test_customers_page_requires_auth(self, api_client: TestClient) -> None:
        r = api_client.get("/admin/customers", follow_redirects=False)
        assert r.status_code == 302

    def test_api_customers_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/customers").status_code == 401
        assert api_client.get("/admin/api/customers/1").status_code == 401

    def test_customers_link_in_sidebar(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/")
        assert r.status_code == 200
        assert 'href="/admin/customers"' in r.text


# â”€â”€ Customer Dashboard â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestCustomerDashboard:
    def test_dashboard_stats_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/customers/dashboard")
        assert r.status_code == 200
        data = r.json()
        assert data["total_customers"] == 0
        assert data["active_customers"] == 0

    def test_dashboard_stats_with_data(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/customers/dashboard")
        assert r.status_code == 200
        data = r.json()
        assert data["total_customers"] == 1
        assert data["active_customers"] == 1

    def test_dashboard_stats_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/customers/dashboard").status_code == 401


# â”€â”€ Customer Licenses & Devices â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestCustomerLicensesDevices:
    def test_get_customer_licenses(self, db_session: Session, api_client: TestClient) -> None:
        customer, lic, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.get(f"/admin/api/customers/{customer.id}/licenses")
        assert r.status_code == 200
        data = r.json()
        assert len(data) >= 1

    def test_get_customer_licenses_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/customers/nonexistent-id/licenses")
        assert r.status_code == 404

    def test_get_customer_devices(self, db_session: Session, api_client: TestClient) -> None:
        customer, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.get(f"/admin/api/customers/{customer.id}/devices")
        assert r.status_code == 200
        data = r.json()
        assert len(data) >= 1

    def test_get_customer_devices_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/customers/nonexistent-id/devices")
        assert r.status_code == 404

    def test_licenses_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/customers/1/licenses").status_code == 401

    def test_devices_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/customers/1/devices").status_code == 401


# â”€â”€ Customer Export â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestCustomerExport:
    def test_export_csv_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/customers/export")
        assert r.status_code == 200
        assert "text/csv" in r.headers.get("content-type", "")
        assert "attachment" in r.headers.get("content-disposition", "")

    def test_export_csv_with_data(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/customers/export")
        assert r.status_code == 200
        lines = r.text.strip().split("\n")
        assert len(lines) >= 2
        assert "admin-test@example.com" in r.text

    def test_export_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/customers/export").status_code == 401


# â”€â”€ Customer Notes â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestCustomerNotes:
    def test_add_note(self, db_session: Session, api_client: TestClient) -> None:
        customer, _, _ = _seed_data(db_session)
        _login(api_client)
        r = api_client.post(f"/admin/api/customers/{customer.id}/notes", data={"content": "Test note"})
        assert r.status_code == 201
        data = r.json()
        assert data["content"] == "Test note"
        assert "id" in data

    def test_add_note_customer_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.post("/admin/api/customers/nonexistent-id/notes", data={"content": "Test"})
        assert r.status_code == 404

    def test_update_note(self, db_session: Session, api_client: TestClient) -> None:
        from app.models.customer_note import CustomerNote

        customer, _, _ = _seed_data(db_session)
        note = CustomerNote(customer_id=customer.id, content="Original", author="admin")
        db_session.add(note)
        db_session.commit()
        _login(api_client)
        r = api_client.put(f"/admin/api/customers/notes/{note.id}", data={"content": "Updated"})
        assert r.status_code == 200
        assert r.json()["content"] == "Updated"

    def test_delete_note(self, db_session: Session, api_client: TestClient) -> None:
        from app.models.customer_note import CustomerNote

        customer, _, _ = _seed_data(db_session)
        note = CustomerNote(customer_id=customer.id, content="To delete", author="admin")
        db_session.add(note)
        db_session.commit()
        _login(api_client)
        r = api_client.delete(f"/admin/api/customers/notes/{note.id}")
        assert r.status_code == 200
        assert r.json()["success"] is True

    def test_notes_require_auth(self, api_client: TestClient) -> None:
        assert api_client.post("/admin/api/customers/1/notes", data={"content": "X"}).status_code == 401
        assert api_client.put("/admin/api/customers/notes/1", data={"content": "X"}).status_code == 401
        assert api_client.delete("/admin/api/customers/notes/1").status_code == 401

    def test_notes_in_profile(self, db_session: Session, api_client: TestClient) -> None:
        from app.models.customer_note import CustomerNote

        customer, _, _ = _seed_data(db_session)
        note = CustomerNote(customer_id=customer.id, content="Profile note", author="admin")
        db_session.add(note)
        db_session.commit()
        _login(api_client)
        r = api_client.get(f"/admin/api/customers/{customer.id}")
        assert r.status_code == 200
        data = r.json()
        assert "notes_list" in data
        assert len(data["notes_list"]) == 1
        assert data["notes_list"][0]["content"] == "Profile note"


# â”€â”€ Customer Upgrade â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestCustomerUpgrade:
    def test_upgrade_customer(self, db_session: Session, api_client: TestClient) -> None:
        _seed_product(db_session, code="AVS_PC_OPTIMIZER")
        customer = _seed_customer(db_session, email="free@example.com", phone="+12025551111")
        sub = CustomerSubscription(
            customer_id=customer.id,
            plan=SubscriptionPlan.FREE.value,
            status=SubscriptionStatus.ACTIVE.value,
        )
        db_session.add(sub)
        db_session.commit()
        _login(api_client)
        r = api_client.post(f"/admin/api/customers/{customer.id}/upgrade")
        assert r.status_code == 200

    def test_upgrade_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.post("/admin/api/customers/nonexistent-id/upgrade")
        assert r.status_code == 404


# â”€â”€ Executive Dashboard â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


class TestExecutiveDashboardSummary:
    def test_summary_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/summary")
        assert r.status_code == 200
        data = r.json()
        assert data["total_customers"] == 0
        assert data["total_licenses"] == 0
        assert data["active_licenses"] == 0

    def test_summary_with_data(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/summary")
        assert r.status_code == 200
        data = r.json()
        assert data["total_customers"] == 1
        assert data["total_licenses"] == 1

    def test_summary_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/summary").status_code == 401


class TestExecutiveDashboardActivity:
    def test_activity_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/activity")
        assert r.status_code == 200
        data = r.json()
        assert "registrations" in data
        assert "logins" in data

    def test_activity_with_data(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/activity")
        assert r.status_code == 200

    def test_activity_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/activity").status_code == 401


class TestExecutiveDashboardCharts:
    def test_charts_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/charts")
        assert r.status_code == 200
        data = r.json()
        assert "license_growth" in data
        assert "activations_by_day" in data
        assert "plan_distribution" in data

    def test_charts_with_data(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/charts?period=30d")
        assert r.status_code == 200

    def test_charts_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/charts").status_code == 401


class TestExecutiveDashboardExpiring:
    def test_expiring_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/expiring")
        assert r.status_code == 200
        assert r.json() == []

    def test_expiring_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/expiring").status_code == 401


class TestExecutiveDashboardDeviceHealth:
    def test_device_health_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/device-health")
        assert r.status_code == 200
        data = r.json()
        assert "active_24h" in data
        assert "inactive_7d" in data
        assert "blocked" in data
        assert "duplicate_fingerprints" in data

    def test_device_health_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/device-health").status_code == 401


class TestExecutiveDashboardSystemHealth:
    def test_system_health(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/system-health")
        assert r.status_code == 200
        data = r.json()
        assert "database_status" in data
        assert "version" in data

    def test_system_health_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/system-health").status_code == 401


class TestExecutiveDashboardRecentActivity:
    def test_recent_activity_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/recent-activity")
        assert r.status_code == 200
        assert r.json() == []

    def test_recent_activity_with_data(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/recent-activity?limit=25")
        assert r.status_code == 200
        data = r.json()
        assert len(data) >= 1

    def test_recent_activity_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/recent-activity").status_code == 401


class TestExecutiveDashboardRecentCustomers:
    def test_recent_customers_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/recent-customers")
        assert r.status_code == 200
        assert r.json() == []

    def test_recent_customers_with_data(self, db_session: Session, api_client: TestClient) -> None:
        _seed_data(db_session)
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/recent-customers?limit=10")
        assert r.status_code == 200
        data = r.json()
        assert len(data) == 1
        assert data[0]["email"] == "admin-test@example.com"

    def test_recent_customers_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/recent-customers").status_code == 401


class TestExecutiveDashboardExport:
    def test_export_csv(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/api/dashboard/export")
        assert r.status_code == 200
        assert "text/csv" in r.headers.get("content-type", "")
        assert "attachment" in r.headers.get("content-disposition", "")

    def test_export_requires_auth(self, api_client: TestClient) -> None:
        assert api_client.get("/admin/api/dashboard/export").status_code == 401


class TestExecutiveDashboardPage:
    def test_dashboard_page_has_elements(self, api_client: TestClient) -> None:
        _login(api_client)
        r = api_client.get("/admin/")
        assert r.status_code == 200
        assert "Executive Dashboard" in r.text
        assert "summaryCards" in r.text
        assert "recentActivity" in r.text

    def test_dashboard_page_requires_auth(self, api_client: TestClient) -> None:
        r = api_client.get("/admin/", follow_redirects=False)
        assert r.status_code == 302
