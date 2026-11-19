"""Tests for the License API endpoints (new entitlement-based architecture).

Covers: admin license listing, detail, status update, expiry extension,
device reset, e-license reissue/revoke, and swagger.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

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
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.product import Product


# ── Helpers ─────────────────────────────────────────────────


def _login(client: TestClient) -> None:
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=False,
    )


def _seed_product(session: Session, code: str = "AVS_PC_OPTIMIZER") -> Product:
    product = Product(name="AVS PC Optimizer", internal_code=code, status="active")
    session.add(product)
    session.flush()
    return product


def _seed_customer(session: Session, email: str = "user@example.com", phone: str = "+1234567890") -> CustomerAccount:
    customer = CustomerAccount(
        id=str(uuid.uuid4()),
        email=email,
        phone_number=phone,
        password_hash="$2b$12$dummyhash",
        first_name="Test",
        last_name="User",
        account_status=AccountStatus.ACTIVE.value,
        role="CUSTOMER",
        email_verified=True,
    )
    session.add(customer)
    session.flush()
    return customer


def _seed_full_license(
    session: Session,
    *,
    email: str = "user@example.com",
    license_key: str = "AVS-TEST-0001",
    status: str = LicenseStatus.ACTIVE.value,
    product_code: str = "AVS_PC_OPTIMIZER",
) -> tuple[CustomerAccount, EntitlementLicense]:
    product = _seed_product(session, product_code)
    # Derive a unique phone from the email to avoid UNIQUE constraint conflicts
    phone = f"+1{abs(hash(email)) % 10**10:010d}"
    customer = _seed_customer(session, email, phone)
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
    license_ = EntitlementLicense(
        uuid=str(uuid.uuid4()),
        license_key=license_key,
        customer_id=customer.id,
        entitlement_id=entitlement.id,
        product_id=product.id,
        edition=Edition.PROFESSIONAL.value,
        status=status,
        activation_type=ActivationType.LIFETIME.value,
        issued_at=datetime.now(timezone.utc),
        signature="dummy-signature",
    )
    session.add(license_)
    session.commit()
    return customer, license_


# ── Admin License Listing ──────────────────────────────────


class TestAdminListLicenses:
    def test_list_licenses_empty(self, api_client: TestClient) -> None:
        _login(api_client)
        resp = api_client.get("/admin/api/licenses")
        assert resp.status_code == 200
        data = resp.json()
        assert "items" in data
        assert "total" in data

    def test_list_licenses_with_data(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        _seed_full_license(db_session, license_key="AVS-LIST-001", product_code="AVS_PC_OPTIMIZER")
        _seed_full_license(db_session, email="user2@example.com", license_key="AVS-LIST-002", product_code="AVS_PC_OPTIMIZER2")

        resp = api_client.get("/admin/api/licenses")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 2

    def test_list_licenses_unauthorized(self, api_client: TestClient) -> None:
        resp = api_client.get("/admin/api/licenses")
        assert resp.status_code == 401

    def test_list_licenses_search(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        _seed_full_license(db_session, license_key="AVS-SEARCH-001", product_code="AVS_SRCH")

        resp = api_client.get("/admin/api/licenses?search=AVS-SEARCH")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 1


# ── Admin License Detail ───────────────────────────────────


class TestAdminLicenseDetail:
    def test_get_license_detail(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        _, lic = _seed_full_license(db_session, license_key="AVS-DET-001", product_code="AVS_DET")

        resp = api_client.get(f"/admin/api/licenses/{lic.id}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["license_key"] == "AVS-DET-001"

    def test_get_license_not_found(self, api_client: TestClient) -> None:
        _login(api_client)
        resp = api_client.get("/admin/api/licenses/99999")
        assert resp.status_code == 404


# ── Admin License Status Update ────────────────────────────


class TestAdminLicenseStatus:
    def test_suspend_license(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        _, lic = _seed_full_license(db_session, license_key="AVS-SUS-001", product_code="AVS_SUS")

        resp = api_client.put(
            f"/admin/api/licenses/{lic.id}/status",
            data={"status": "SUSPENDED"},
        )
        assert resp.status_code == 200

    def test_revoke_license(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        _, lic = _seed_full_license(db_session, license_key="AVS-REVO-001", product_code="AVS_REVO")

        resp = api_client.put(
            f"/admin/api/licenses/{lic.id}/status",
            data={"status": "REVOKED"},
        )
        assert resp.status_code == 200

    def test_reactivate_license(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        _, lic = _seed_full_license(db_session, license_key="AVS-REAC-001", status=LicenseStatus.SUSPENDED.value, product_code="AVS_REAC")

        resp = api_client.put(
            f"/admin/api/licenses/{lic.id}/status",
            data={"status": "ACTIVE"},
        )
        assert resp.status_code == 200


# ── Admin License Expiry Extension ─────────────────────────


class TestAdminLicenseExpiry:
    def test_extend_expiry(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        _, lic = _seed_full_license(db_session, license_key="AVS-EXT-001", product_code="AVS_EXT")

        from datetime import timedelta
        future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        resp = api_client.put(
            f"/admin/api/licenses/{lic.id}/expiry",
            data={"expiry_date": future},
        )
        assert resp.status_code == 200


# ── Admin Device Reset ─────────────────────────────────────


class TestAdminDeviceReset:
    def test_reset_devices(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        _, lic = _seed_full_license(db_session, license_key="AVS-RST-001", product_code="AVS_RST")

        resp = api_client.post(f"/admin/api/licenses/{lic.id}/reset-devices")
        assert resp.status_code == 200


# ── E-License Reissue & Revoke ─────────────────────────────


class TestELicenseReissue:
    def test_reissue_license(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        _, lic = _seed_full_license(db_session, license_key="AVS-REIS-001", product_code="AVS_REIS")

        resp = api_client.post(
            "/admin/api/e-licenses/reissue",
            json={"license_id": lic.id},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["license_key"] != "AVS-REIS-001"

    def test_revoke_e_license(self, db_session: Session, api_client: TestClient) -> None:
        _login(api_client)
        _, lic = _seed_full_license(db_session, license_key="AVS-EREV-001", product_code="AVS_EREV")

        resp = api_client.post(
            "/admin/api/e-licenses/revoke",
            json={"license_id": lic.id, "reason": "Test revocation"},
        )
        assert resp.status_code == 200


# ── Swagger / OpenAPI ───────────────────────────────────────


class TestSwagger:
    def test_docs_hidden_without_debug(self, api_client: TestClient) -> None:
        # APP_DEBUG=false in tests — docs/openapi must be closed (dev-only surface).
        assert api_client.get("/docs").status_code == 404
        assert api_client.get("/openapi.json").status_code == 404

    def test_openapi_has_admin_license_endpoints(self, monkeypatch) -> None:
        # With debug enabled the schema still exposes the admin endpoints.
        from app.config.settings import get_settings
        from app.main import create_app

        monkeypatch.setenv("APP_DEBUG", "true")
        get_settings.cache_clear()
        try:
            debug_client = TestClient(create_app())
            response = debug_client.get("/openapi.json")
            assert response.status_code == 200
            paths = response.json()["paths"]
            assert any("/api/licenses" in p for p in paths)
        finally:
            get_settings.cache_clear()


# ── Desktop SDK endpoints (/api/licenses/*) ────────────────


class TestLicensesSDK:
    def test_activate_success(self, db_session: Session, api_client: TestClient) -> None:
        _seed_full_license(db_session, license_key="AVS-SDK-0001")
        resp = api_client.post("/api/licenses/activate", json={
            "email": "user@example.com",
            "license_key": "AVS-SDK-0001",
            "device_fingerprint": "fp-sdk-device-0001",
            "device_name": "DESKTOP-1",
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["activation_success"] is True
        assert data["edition"] == "PROFESSIONAL"
        assert data["remaining_devices"] >= 0

    def test_activate_unknown_key(self, api_client: TestClient) -> None:
        resp = api_client.post("/api/licenses/activate", json={
            "email": "user@example.com",
            "license_key": "AVS-NOPE-9999",
            "device_fingerprint": "fp-sdk-device-0001",
        })
        assert resp.status_code == 404
        assert resp.json()["detail"]["error_code"] == "LICENSE_NOT_FOUND"

    def test_activate_email_mismatch(self, db_session: Session, api_client: TestClient) -> None:
        _seed_full_license(db_session, license_key="AVS-SDK-0002")
        resp = api_client.post("/api/licenses/activate", json={
            "email": "attacker@example.com",
            "license_key": "AVS-SDK-0002",
            "device_fingerprint": "fp-sdk-device-0002",
        })
        assert resp.status_code == 403
        assert resp.json()["detail"]["error_code"] == "EMAIL_MISMATCH"

    def test_activate_revoked(self, db_session: Session, api_client: TestClient) -> None:
        _seed_full_license(
            db_session, license_key="AVS-SDK-0003", status=LicenseStatus.REVOKED.value
        )
        resp = api_client.post("/api/licenses/activate", json={
            "email": "user@example.com",
            "license_key": "AVS-SDK-0003",
            "device_fingerprint": "fp-sdk-device-0003",
        })
        assert resp.status_code == 403
        assert resp.json()["detail"]["error_code"] == "LICENSE_REVOKED"

    def test_validate_active_device(self, db_session: Session, api_client: TestClient) -> None:
        _seed_full_license(db_session, license_key="AVS-SDK-0004")
        api_client.post("/api/licenses/activate", json={
            "email": "user@example.com",
            "license_key": "AVS-SDK-0004",
            "device_fingerprint": "fp-sdk-device-0004",
        })
        resp = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-SDK-0004",
            "device_fingerprint": "fp-sdk-device-0004",
        })
        assert resp.status_code == 200
        assert resp.json()["valid"] is True

    def test_validate_unregistered_device(self, db_session: Session, api_client: TestClient) -> None:
        _seed_full_license(db_session, license_key="AVS-SDK-0005")
        resp = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-SDK-0005",
            "device_fingerprint": "fp-never-registered",
        })
        assert resp.status_code == 403
        assert resp.json()["detail"]["error_code"] == "WRONG_DEVICE"

    def test_deactivate_roundtrip(self, db_session: Session, api_client: TestClient) -> None:
        _seed_full_license(db_session, license_key="AVS-SDK-0006")
        api_client.post("/api/licenses/activate", json={
            "email": "user@example.com",
            "license_key": "AVS-SDK-0006",
            "device_fingerprint": "fp-sdk-device-0006",
        })
        resp = api_client.post("/api/licenses/deactivate", json={
            "license_key": "AVS-SDK-0006",
            "device_fingerprint": "fp-sdk-device-0006",
            "email": "user@example.com",
        })
        assert resp.status_code == 200
        assert resp.json()["success"] is True
        # After deactivation, validate must reject the device
        resp2 = api_client.post("/api/licenses/validate", json={
            "license_key": "AVS-SDK-0006",
            "device_fingerprint": "fp-sdk-device-0006",
        })
        assert resp2.status_code == 403
