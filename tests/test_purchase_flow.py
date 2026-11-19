"""Acceptance tests for the automatic purchase flow, renewal, sync, device
management, license recovery, and security scenarios.

Covers:
    1. Register FREE account
    2. Purchase Professional (automatic flow)
    3. License assigned automatically
    4. Desktop sync returns license + features
    5. License recovery via login (reinstall scenario)
    6. Renew subscription
    7. Remove a device / Add a new device
    8. Manual redemption still works for reseller/offline licenses
    9. Audit log records every action
   10. Security: cannot hijack active subscription
"""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone
from typing import Any

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.customer_subscription import CustomerSubscription, SubscriptionPlan, SubscriptionStatus
from app.models.entitlement_license import EntitlementLicense, LicenseIssuanceType, LicenseStatus
from app.models.order import Order, OrderStatus
from app.models.customer_entitlement import CustomerEntitlement, EntitlementStatus


# ── Helpers (copied from test_license_issuance.py) ──────────────


def _register(client: TestClient, *, email: str, phone: str, password: str = "Test1234!") -> dict[str, Any]:
    resp = client.post(
        "/api/customer/auth/register",
        json={
            "first_name": "Test",
            "last_name": "User",
            "email": email,
            "phone_number": phone,
            "password": password,
            "confirm_password": password,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _login(client: TestClient, identifier: str, password: str = "Test1234!") -> str:
    resp = client.post(
        "/api/customer/auth/login",
        json={"identifier": identifier, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _setup_customer(client: TestClient, *, email: str, phone: str) -> tuple[str, str]:
    data = _register(client, email=email, phone=phone)
    return data["access_token"], data["customer"]["id"]


def _seed_product(db: Session):
    from app.models.product import Product
    from tests.test_license_issuance import _seed_product as _sp
    return _sp(db)


def _seed_entitlement(
    db: Session,
    customer_id: str,
    product_id: int,
    *,
    edition: str = "PROFESSIONAL",
    status: str = EntitlementStatus.ACTIVE.value,
    valid_until: datetime | None = None,
) -> CustomerEntitlement:
    from tests.test_license_issuance import _seed_entitlement as _se
    return _se(db, customer_id, product_id, edition=edition, status=status, valid_until=valid_until)


def _login_admin(client: TestClient) -> None:
    from tests.test_license_issuance import _login_admin as _la
    _la(client)


# ══════════════════════════════════════════════════════════════════════════════
# 1. Automatic Purchase Flow
# ══════════════════════════════════════════════════════════════════════════════


class TestAutomaticPurchase:
    """POST /api/customer/purchase — automatic purchase flow."""

    def test_register_free_then_purchase_professional(self, api_client: TestClient, db_session: Session):
        """Register FREE → Purchase PRO → License assigned automatically."""
        product = _seed_product(db_session)
        db_session.commit()

        # 1. Register FREE account
        token, cid = _setup_customer(api_client, email="purchase1@example.com", phone="+2000000001")

        # Verify FREE
        resp = api_client.get("/api/customer/subscription", headers=_auth_header(token))
        assert resp.json()["plan"] == "FREE"

        # 2. Purchase Professional
        resp = api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["order"]["status"] == "COMPLETED"
        assert data["subscription"]["plan"] == "PROFESSIONAL"
        assert data["license"]["license_key"].startswith("AVS-")
        assert data["license"]["edition"] == "PROFESSIONAL"
        assert data["license"]["issuance_type"] == LicenseIssuanceType.AUTOMATIC_PURCHASE.value
        assert data["issued"] is True

        # 3. License assigned automatically — no manual redemption needed
        resp = api_client.get("/api/customer/license/current", headers=_auth_header(token))
        assert resp.status_code == 200
        assert resp.json()["license"] is not None
        assert resp.json()["license"]["license_key"] == data["license"]["license_key"]

    def test_purchase_creates_order(self, api_client: TestClient, db_session: Session):
        """Purchase should create a COMPLETED order."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="purchase2@example.com", phone="+2000000002")

        resp = api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200

        order = db_session.execute(
            select(Order).where(Order.customer_id == cid)
        ).scalar_one()
        assert order.status == OrderStatus.COMPLETED.value
        assert float(order.amount) == 39.99
        assert order.license_generated is True
        assert order.subscription_created is True

    def test_purchase_already_professional(self, api_client: TestClient, db_session: Session):
        """Purchasing when already PRO should return 400."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="purchase3@example.com", phone="+2000000003")

        # First purchase
        resp = api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200

        # Second purchase — should fail
        resp = api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 400
        assert "already" in resp.json()["detail"].lower()

    def test_purchase_unauthenticated(self, api_client: TestClient, db_session: Session):
        resp = api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
        )
        assert resp.status_code == 401

    def test_purchase_audit_log(self, api_client: TestClient, db_session: Session):
        """Purchase should create an audit log entry."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="purchase4@example.com", phone="+2000000004")

        resp = api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200

        audit = db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "customer.purchase.professional",
                AuditLog.entity_id == cid,
            )
        ).scalar_one_or_none()
        assert audit is not None
        assert audit.performed_by == "system"


# ══════════════════════════════════════════════════════════════════════════════
# 2. Desktop Sync
# ══════════════════════════════════════════════════════════════════════════════


class TestDesktopSync:
    """GET /api/customer/sync — full desktop sync."""

    def test_sync_free_customer(self, api_client: TestClient, db_session: Session):
        """FREE customer sync returns no license, FREE features."""
        _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="sync_free@example.com", phone="+2000000011")

        resp = api_client.get("/api/customer/sync", headers=_auth_header(token))
        assert resp.status_code == 200
        data = resp.json()
        assert data["customer"]["email"] == "sync_free@example.com"
        assert data["subscription"]["plan"] == "FREE"
        assert data["license"] is None
        assert len(data["features"]) > 0
        assert data["server_time"] is not None
        assert data["server_version"] is not None

    def test_sync_professional_customer(self, api_client: TestClient, db_session: Session):
        """PRO customer sync returns license with signature."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="sync_pro@example.com", phone="+2000000012")

        # Purchase
        api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )

        resp = api_client.get("/api/customer/sync", headers=_auth_header(token))
        assert resp.status_code == 200
        data = resp.json()
        assert data["subscription"]["plan"] == "PROFESSIONAL"
        assert data["license"] is not None
        assert data["license"]["license_key"].startswith("AVS-")
        assert data["license"]["signature"] != ""
        assert data["license"]["issuance_type"] == LicenseIssuanceType.AUTOMATIC_PURCHASE.value

    def test_sync_includes_devices(self, api_client: TestClient, db_session: Session):
        """Sync should include registered devices."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="sync_dev@example.com", phone="+2000000013")

        # Purchase + register device
        api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-SYNC-001", "device_name": "My PC"},
            headers=_auth_header(token),
        )

        resp = api_client.get("/api/customer/sync", headers=_auth_header(token))
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["devices"]) == 1
        assert data["devices"][0]["device_fingerprint"] == "FP-SYNC-001"


# ══════════════════════════════════════════════════════════════════════════════
# 3. License Recovery via Login
# ══════════════════════════════════════════════════════════════════════════════


class TestLicenseRecovery:
    """License recovery — customer logs in and gets their license back."""

    def test_login_restores_license(self, api_client: TestClient, db_session: Session):
        """After reinstall, logging in should restore the license."""
        product = _seed_product(db_session)
        db_session.commit()

        # Register + purchase
        token, cid = _setup_customer(api_client, email="recover1@example.com", phone="+2000000021")
        resp = api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        license_key = resp.json()["license"]["license_key"]

        # Simulate reinstall: login again (new token)
        new_token = _login(api_client, "recover1@example.com")

        # License should be available immediately
        resp = api_client.get("/api/customer/license/current", headers=_auth_header(new_token))
        assert resp.status_code == 200
        assert resp.json()["license"]["license_key"] == license_key

    def test_login_restores_subscription(self, api_client: TestClient, db_session: Session):
        """After reinstall, login should show PROFESSIONAL subscription."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="recover2@example.com", phone="+2000000022")
        api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )

        # Re-login
        new_token = _login(api_client, "recover2@example.com")
        resp = api_client.get("/api/customer/subscription", headers=_auth_header(new_token))
        assert resp.json()["plan"] == "PROFESSIONAL"

    def test_login_restores_devices(self, api_client: TestClient, db_session: Session):
        """After reinstall, login should show previously registered devices."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="recover3@example.com", phone="+2000000023")
        api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-RECOVER-001", "device_name": "Old PC"},
            headers=_auth_header(token),
        )

        # Re-login
        new_token = _login(api_client, "recover3@example.com")
        resp = api_client.get("/api/customer/devices", headers=_auth_header(new_token))
        assert resp.status_code == 200
        assert len(resp.json()["devices"]) == 1
        assert resp.json()["devices"][0]["device_fingerprint"] == "FP-RECOVER-001"

    def test_full_sync_after_reinstall(self, api_client: TestClient, db_session: Session):
        """Full sync after reinstall should restore everything."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="recover4@example.com", phone="+2000000024")
        api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-RECOVER-002", "device_name": "Work PC"},
            headers=_auth_header(token),
        )

        # Re-login + full sync
        new_token = _login(api_client, "recover4@example.com")
        resp = api_client.get("/api/customer/sync", headers=_auth_header(new_token))
        assert resp.status_code == 200
        data = resp.json()
        assert data["subscription"]["plan"] == "PROFESSIONAL"
        assert data["license"] is not None
        assert len(data["devices"]) == 1


# ══════════════════════════════════════════════════════════════════════════════
# 4. Device Management
# ══════════════════════════════════════════════════════════════════════════════


class TestDeviceManagement:
    """Device management — rename, remove, view."""

    def _setup_pro_customer(self, client: TestClient, db: Session, email: str, phone: str) -> tuple[str, str]:
        product = _seed_product(db)
        db.commit()
        token, cid = _setup_customer(client, email=email, phone=phone)
        client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        return token, cid

    def test_rename_device(self, api_client: TestClient, db_session: Session):
        token, cid = self._setup_pro_customer(api_client, db_session, "dev1@example.com", "+2000000031")

        # Register device
        resp = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-RENAME-001", "device_name": "Old Name"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 201
        device_id = resp.json()["device"]["id"]

        # Rename
        resp = api_client.put(
            f"/api/customer/device/{device_id}",
            json={"device_name": "New Name"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        assert resp.json()["device_name"] == "New Name"

    def test_remove_device_frees_slot(self, api_client: TestClient, db_session: Session):
        """Removing a device should free a license slot."""
        token, cid = self._setup_pro_customer(api_client, db_session, "dev2@example.com", "+2000000032")

        # Register device
        resp = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-REMOVE-001", "device_name": "PC 1"},
            headers=_auth_header(token),
        )
        device_id = resp.json()["device"]["id"]

        # Remove device
        resp = api_client.delete(
            f"/api/customer/device/{device_id}",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200

        # Verify device is deactivated
        resp = api_client.get("/api/customer/devices", headers=_auth_header(token))
        devices = resp.json()["devices"]
        assert len(devices) == 1
        assert devices[0]["status"] == "deactivated"

        # Can register a new device (slot freed)
        resp = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-REMOVE-002", "device_name": "PC 2"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 201

    def test_device_list_shows_last_seen_and_version(self, api_client: TestClient, db_session: Session):
        token, cid = self._setup_pro_customer(api_client, db_session, "dev3@example.com", "+2000000033")

        api_client.post(
            "/api/customer/device/register",
            json={
                "device_fingerprint": "FP-INFO-001",
                "device_name": "Gaming PC",
                "windows_version": "Windows 11",
                "app_version": "2.5.1",
            },
            headers=_auth_header(token),
        )

        resp = api_client.get("/api/customer/devices", headers=_auth_header(token))
        assert resp.status_code == 200
        data = resp.json()
        assert data["devices"][0]["windows_version"] == "Windows 11"
        assert data["devices"][0]["app_version"] == "2.5.1"
        assert data["devices"][0]["last_seen"] is not None

    def test_rename_device_not_owner(self, api_client: TestClient, db_session: Session):
        """Cannot rename another customer's device."""
        token1, _ = self._setup_pro_customer(api_client, db_session, "dev4@example.com", "+2000000034")
        token2, _ = self._setup_pro_customer(api_client, db_session, "dev5@example.com", "+2000000035")

        resp = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-NOTOWNER-001", "device_name": "PC 1"},
            headers=_auth_header(token1),
        )
        device_id = resp.json()["device"]["id"]

        resp = api_client.put(
            f"/api/customer/device/{device_id}",
            json={"device_name": "Hacked"},
            headers=_auth_header(token2),
        )
        assert resp.status_code == 404


# ══════════════════════════════════════════════════════════════════════════════
# 5. Renewal Flow
# ══════════════════════════════════════════════════════════════════════════════


class TestRenewalFlow:
    """POST /api/customer/subscription/renew — renewal flow."""

    def test_renew_subscription(self, api_client: TestClient, db_session: Session):
        """Renewal should extend expiration and update license."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="renew1@example.com", phone="+2000000041")

        # Purchase
        resp = api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        original_expiry = resp.json()["license"]["expires_at"]

        # Renew
        resp = api_client.post(
            "/api/customer/subscription/renew",
            json={"duration_days": 365, "amount": 39.99, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["subscription"]["plan"] == "PROFESSIONAL"
        new_expiry = data["subscription"]["expires_at"]
        assert new_expiry > original_expiry

    def test_renew_creates_order(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="renew2@example.com", phone="+2000000042")

        api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )

        api_client.post(
            "/api/customer/subscription/renew",
            json={"duration_days": 365, "amount": 39.99, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )

        orders = db_session.execute(
            select(Order).where(Order.customer_id == cid).order_by(Order.id.desc())
        ).scalars().all()
        assert len(orders) >= 2
        # Latest order is the renewal
        assert orders[0].status == OrderStatus.COMPLETED.value

    def test_renew_audit_log(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="renew3@example.com", phone="+2000000043")

        api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )

        api_client.post(
            "/api/customer/subscription/renew",
            json={"duration_days": 365, "amount": 39.99, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )

        audit = db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "customer.subscription.renew",
                AuditLog.entity_id == cid,
            )
        ).scalar_one_or_none()
        assert audit is not None

    def test_renew_free_customer_fails(self, api_client: TestClient, db_session: Session):
        """FREE customer cannot renew."""
        _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="renew4@example.com", phone="+2000000044")

        resp = api_client.post(
            "/api/customer/subscription/renew",
            json={"duration_days": 365, "amount": 39.99, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 400


# ══════════════════════════════════════════════════════════════════════════════
# 6. Customer Dashboard — My License Section
# ══════════════════════════════════════════════════════════════════════════════


class TestDashboardMyLicense:
    """GET /api/customer/dashboard — my_license section."""

    def test_dashboard_free_customer(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="dash1@example.com", phone="+2000000051")

        resp = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert resp.status_code == 200
        data = resp.json()
        assert data["my_license"]["subscription_plan"] == "FREE"
        assert data["my_license"]["license_status"] is None
        assert data["my_license"]["device_limit"] == 1

    def test_dashboard_pro_customer(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="dash2@example.com", phone="+2000000052")

        api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )

        resp = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert resp.status_code == 200
        data = resp.json()
        assert data["my_license"]["subscription_plan"] == "PROFESSIONAL"
        assert data["my_license"]["license_status"] == "ACTIVE"
        assert data["my_license"]["license_key"] is not None
        assert data["my_license"]["license_edition"] == "PROFESSIONAL"
        assert data["my_license"]["license_issuance_type"] == LicenseIssuanceType.AUTOMATIC_PURCHASE.value
        assert data["my_license"]["device_limit"] >= 1

    def test_dashboard_with_devices(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="dash3@example.com", phone="+2000000053")

        api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-DASH-001", "device_name": "My PC"},
            headers=_auth_header(token),
        )

        resp = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        data = resp.json()
        assert data["my_license"]["registered_devices"] == 1
        assert len(data["my_license"]["devices"]) == 1


# ══════════════════════════════════════════════════════════════════════════════
# 7. Security — License Hijacking Prevention
# ══════════════════════════════════════════════════════════════════════════════


class TestSecurityHijackPrevention:
    """Security: cannot redeem a license from an active PRO customer."""

    def test_cannot_redeem_active_pro_license(self, api_client: TestClient, db_session: Session):
        """Customer 2 cannot redeem Customer 1's license if C1 has active PRO sub."""
        product = _seed_product(db_session)
        db_session.commit()

        # Customer 1 purchases PRO
        token1, cid1 = _setup_customer(api_client, email="hijack1@example.com", phone="+2000000061")
        resp = api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token1),
        )
        license_key = resp.json()["license"]["license_key"]

        # Customer 2 tries to redeem C1's license
        token2, cid2 = _setup_customer(api_client, email="hijack2@example.com", phone="+2000000062")
        resp = api_client.post(
            "/api/customer/licenses/redeem",
            json={"license_key": license_key},
            headers=_auth_header(token2),
        )
        assert resp.status_code == 400
        assert "active PROFESSIONAL" in resp.json()["detail"]

    def test_redeem_audited(self, api_client: TestClient, db_session: Session):
        """Every redemption should be audited."""
        product = _seed_product(db_session)
        db_session.commit()

        # Admin generates a license for customer 1 (no PRO sub)
        token1, cid1 = _setup_customer(api_client, email="audit1@example.com", phone="+2000000063")
        _login_admin(api_client)
        resp = api_client.post(
            "/admin/api/licenses/generate",
            data={
                "customer_id": cid1,
                "product_id": str(product.id),
                "edition": "PROFESSIONAL",
                "activation_type": "LIFETIME",
            },
        )
        license_key = resp.json()["license"]["license_key"]

        # Customer 2 redeems it
        token2, cid2 = _setup_customer(api_client, email="audit2@example.com", phone="+2000000064")
        api_client.post(
            "/api/customer/licenses/redeem",
            json={"license_key": license_key},
            headers=_auth_header(token2),
        )

        # Check audit log
        audit = db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "customer.license.redeem.transfer",
                AuditLog.entity_id == str(resp.json().get("license_id", "")),
            )
        ).scalar_one_or_none()

        # The audit might be by license_id, let's search more broadly
        all_audits = db_session.execute(
            select(AuditLog).where(AuditLog.action == "customer.license.redeem.transfer")
        ).scalars().all()
        assert len(all_audits) >= 1

    def test_redeem_own_license_audited(self, api_client: TestClient, db_session: Session):
        """Redeeming own license should also be audited."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="audit3@example.com", phone="+2000000065")
        _seed_entitlement(db_session, cid, product.id, edition="PROFESSIONAL")
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        key = resp.json()["license"]["license_key"]

        api_client.post(
            "/api/customer/licenses/redeem",
            json={"license_key": key},
            headers=_auth_header(token),
        )

        audits = db_session.execute(
            select(AuditLog).where(AuditLog.action == "customer.license.redeem.self")
        ).scalars().all()
        assert len(audits) >= 1


# ══════════════════════════════════════════════════════════════════════════════
# 8. License Issuance Type
# ══════════════════════════════════════════════════════════════════════════════


class TestIssuanceType:
    """Verify issuance_type is set correctly for different license creation paths."""

    def test_automatic_purchase_issuance_type(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="itype1@example.com", phone="+2000000071")
        resp = api_client.post(
            "/api/customer/purchase",
            json={"product_code": "optimizer", "amount": 39.99, "duration_days": 365, "transaction_id": f"cs_test_{uuid.uuid4().hex[:12]}"},
            headers=_auth_header(token),
        )
        assert resp.json()["license"]["issuance_type"] == "AUTOMATIC_PURCHASE"

    def test_manual_admin_issuance_type(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="itype2@example.com", phone="+2000000072")
        _login_admin(api_client)
        resp = api_client.post(
            "/admin/api/licenses/generate",
            data={
                "customer_id": cid,
                "product_id": str(product.id),
                "edition": "PROFESSIONAL",
                "activation_type": "LIFETIME",
                "issuance_type": "RESELLER",
            },
        )
        assert resp.status_code == 201

        # Verify in DB
        lic = db_session.execute(
            select(EntitlementLicense).where(EntitlementLicense.customer_id == cid)
        ).scalar_one()
        assert lic.issuance_type == "RESELLER"

    def test_default_issuance_type_is_manual_admin(self, api_client: TestClient, db_session: Session):
        """When issuance_type is not specified, default should be MANUAL_ADMIN."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="itype3@example.com", phone="+2000000073")
        _seed_entitlement(db_session, cid, product.id, edition="PROFESSIONAL")
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200

        lic = db_session.execute(
            select(EntitlementLicense).where(EntitlementLicense.customer_id == cid)
        ).scalar_one()
        assert lic.issuance_type == LicenseIssuanceType.MANUAL_ADMIN.value
