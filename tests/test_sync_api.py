"""Tests for the Desktop Sync API and Device Management endpoints.

Tests cover:
- GET /api/customer/sync — full sync response
- GET /api/customer/profile — customer profile sync
- GET /api/customer/subscription/current — subscription sync
- GET /api/customer/license/current — license sync
- POST /api/customer/license/refresh — license refresh
- GET /api/customer/features — feature flags sync
- GET /api/customer/devices — device list
- POST /api/customer/device/register — device registration with limit enforcement
- POST /api/customer/device/heartbeat — device heartbeat
- DELETE /api/customer/device/{device_id} — device removal
"""

from __future__ import annotations

import uuid as _uuid
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.customer_account import CustomerAccount
from app.models.customer_subscription import (
    CustomerSubscription,
    SubscriptionPlan,
    SubscriptionStatus,
)
from app.models.customer_entitlement import CustomerEntitlement, EntitlementStatus
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.product import Product, ProductDownload
from app.models.device import Device

VALID_PASSWORD = "TestPass123!"


# ── Helpers ───────────────────────────────────────────────────


def _register(client: TestClient, *, email: str, phone: str) -> dict:
    r = client.post(
        "/api/customer/auth/register",
        json={
            "first_name": "Sync",
            "last_name": "Test",
            "email": email,
            "phone_number": phone,
            "password": VALID_PASSWORD,
            "confirm_password": VALID_PASSWORD,
        },
    )
    assert r.status_code == 201, f"Register failed: {r.status_code} {r.text}"
    return r.json()


def _login(client: TestClient, *, email: str) -> dict:
    r = client.post(
        "/api/customer/auth/login",
        json={"identifier": email, "password": VALID_PASSWORD},
    )
    assert r.status_code == 200, f"Login failed: {r.status_code} {r.text}"
    return r.json()


def _auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _seed_product(db: Session, *, max_devices: int = 1) -> Product:
    p = Product(
        name="AVS Shield Optimizer",
        internal_code="AVS_PC_OPTIMIZER",
        short_name="Optimizer",
        display_name="AVS Shield Optimizer",
        description="PC optimization suite",
        category="Utility",
        product_type="software",
        edition="Standard",
        current_version="1.0.0",
        platform="Windows",
        download_url="https://downloads.avsshield.com/optimizer/setup.exe",
        status="active",
        sort_order=1,
        is_free=True,
        supports_trial=False,
        supports_subscription=True,
        max_devices=max_devices,
    )
    db.add(p)
    db.flush()
    dl = ProductDownload(
        product_id=p.id,
        platform="Windows",
        download_url="https://downloads.avsshield.com/optimizer/setup.exe",
        version="1.0.0",
        is_active=True,
    )
    db.add(dl)
    return p


def _admin_login(client: TestClient):
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
    )


def _upgrade_customer(client: TestClient, customer_id: str):
    _admin_login(client)
    r = client.post(f"/admin/api/customers/{customer_id}/upgrade")
    assert r.status_code == 200, f"Upgrade failed: {r.status_code} {r.text}"
    return r.json()


# ── Sync Endpoint Tests ───────────────────────────────────────


class TestSyncEndpoint:
    """GET /api/customer/sync — full desktop sync."""

    def test_sync_free_customer(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="sync_free@example.com", phone="+1000000010")
        token = reg["access_token"]

        r = api_client.get("/api/customer/sync", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["customer"]["email"] == "sync_free@example.com"
        assert data["subscription"]["plan"] == "FREE"
        assert data["subscription"]["status"] == "ACTIVE"
        assert data["license"] is None
        assert "pc_scan" in data["features"]
        assert data["devices"] == []
        assert "server_time" in data

    def test_sync_professional_customer(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, max_devices=3)
        db_session.commit()

        reg = _register(api_client, email="sync_pro@example.com", phone="+1000000011")
        token = reg["access_token"]
        cid = reg["customer"]["id"]

        _upgrade_customer(api_client, cid)

        r = api_client.get("/api/customer/sync", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["subscription"]["plan"] == "PROFESSIONAL"
        assert data["license"] is not None
        assert data["license"]["license_key"].startswith("AVS-")
        assert data["license"]["edition"] == "PROFESSIONAL"
        assert "deep_clean" in data["features"]

    def test_sync_unauthenticated(self, api_client: TestClient):
        r = api_client.get("/api/customer/sync")
        assert r.status_code == 401


class TestProfileSync:
    """GET /api/customer/profile — customer profile for sync."""

    def test_get_profile(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="profile_sync@example.com", phone="+1000000012")
        token = reg["access_token"]

        r = api_client.get("/api/customer/profile", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["email"] == "profile_sync@example.com"
        assert data["first_name"] == "Sync"
        assert data["account_status"] == "ACTIVE"


class TestSubscriptionSync:
    """GET /api/customer/subscription/current."""

    def test_get_subscription_free(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="sub_sync@example.com", phone="+1000000013")
        token = reg["access_token"]

        r = api_client.get("/api/customer/subscription/current", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["plan"] == "FREE"
        assert "features" in data
        assert "pc_scan" in data["features"]


class TestLicenseSync:
    """GET /api/customer/license/current and POST /api/customer/license/refresh."""

    def test_get_license_free_returns_null(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="lic_sync_free@example.com", phone="+1000000014")
        token = reg["access_token"]

        r = api_client.get("/api/customer/license/current", headers=_auth_header(token))
        assert r.status_code == 200
        assert r.json()["license"] is None

    def test_get_license_professional(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="lic_sync_pro@example.com", phone="+1000000015")
        token = reg["access_token"]
        cid = reg["customer"]["id"]

        _upgrade_customer(api_client, cid)

        r = api_client.get("/api/customer/license/current", headers=_auth_header(token))
        assert r.status_code == 200
        lic = r.json()["license"]
        assert lic is not None
        assert lic["license_key"].startswith("AVS-")
        assert lic["edition"] == "PROFESSIONAL"
        assert "signature" in lic
        assert "product_code" in lic

    def test_refresh_license_no_license(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="lic_refresh_free@example.com", phone="+1000000016")
        token = reg["access_token"]

        r = api_client.post("/api/customer/license/refresh", headers=_auth_header(token))
        assert r.status_code == 400

    def test_refresh_license_professional(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="lic_refresh_pro@example.com", phone="+1000000017")
        token = reg["access_token"]
        cid = reg["customer"]["id"]

        _upgrade_customer(api_client, cid)

        r = api_client.post("/api/customer/license/refresh", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["refreshed"] is True
        assert data["license"]["license_key"].startswith("AVS-")


class TestFeaturesSync:
    """GET /api/customer/features."""

    def test_get_features_free(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="feat_sync@example.com", phone="+1000000018")
        token = reg["access_token"]

        r = api_client.get("/api/customer/features", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["plan"] == "FREE"
        assert "pc_scan" in data["features"]
        assert "deep_clean" not in data["features"]

    def test_get_features_professional(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="feat_pro@example.com", phone="+1000000019")
        token = reg["access_token"]
        cid = reg["customer"]["id"]

        _upgrade_customer(api_client, cid)

        r = api_client.get("/api/customer/features", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["plan"] == "PROFESSIONAL"
        assert "deep_clean" in data["features"]
        assert "real_time_protection" in data["features"]


# ── Device Management Tests ───────────────────────────────────


class TestDeviceRegistration:
    """POST /api/customer/device/register — device registration with limit enforcement."""

    def test_register_device_free_customer_success(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="dev_free@example.com", phone="+1000000020")
        token = reg["access_token"]

        r = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-001", "device_name": "My PC"},
            headers=_auth_header(token),
        )
        assert r.status_code == 201
        data = r.json()
        assert data["device"]["device_fingerprint"] == "FP-001"
        assert data["device"]["status"] == "active"
        assert data["device"]["device_name"] == "My PC"
        assert data["license_key"] is None

    def test_register_device_professional_success(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, max_devices=3)
        db_session.commit()

        reg = _register(api_client, email="dev_pro@example.com", phone="+1000000021")
        token = reg["access_token"]
        cid = reg["customer"]["id"]

        _upgrade_customer(api_client, cid)

        r = api_client.post(
            "/api/customer/device/register",
            json={
                "device_fingerprint": "FP-001",
                "device_name": "My PC",
                "windows_version": "Windows 11",
                "app_version": "1.0.0",
            },
            headers=_auth_header(token),
        )
        assert r.status_code == 201
        data = r.json()
        assert data["device"]["device_fingerprint"] == "FP-001"
        assert data["device"]["status"] == "active"
        assert data["device"]["device_name"] == "My PC"
        assert data["license_key"] is not None

    def test_register_device_limit_enforced(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, max_devices=1)
        db_session.commit()

        reg = _register(api_client, email="dev_limit@example.com", phone="+1000000022")
        token = reg["access_token"]
        cid = reg["customer"]["id"]

        _upgrade_customer(api_client, cid)

        # First device — OK
        r1 = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-A", "device_name": "PC-A"},
            headers=_auth_header(token),
        )
        assert r1.status_code == 201

        # Second device — should fail (limit=1)
        r2 = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-B", "device_name": "PC-B"},
            headers=_auth_header(token),
        )
        assert r2.status_code == 409
        assert "limit" in r2.json()["detail"].lower()

    def test_register_same_fingerprint_reactivates(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, max_devices=2)
        db_session.commit()

        reg = _register(api_client, email="dev_react@example.com", phone="+1000000023")
        token = reg["access_token"]
        cid = reg["customer"]["id"]

        _upgrade_customer(api_client, cid)

        # Register
        r1 = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-SAME", "device_name": "PC-1"},
            headers=_auth_header(token),
        )
        assert r1.status_code == 201
        dev_id = r1.json()["device"]["id"]

        # Remove device
        r2 = api_client.delete(f"/api/customer/device/{dev_id}", headers=_auth_header(token))
        assert r2.status_code == 200

        # Passive re-register is blocked — a user-removed device only
        # comes back on a fresh credential check (desktop auth), not a
        # silent re-registration.
        r3 = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-SAME", "device_name": "PC-1-Updated"},
            headers=_auth_header(token),
        )
        assert r3.status_code == 400
        assert "removed" in r3.json()["detail"].lower()

        # Fresh desktop auth reactivates the same device row
        r4 = api_client.post(
            "/api/customer/desktop/auth",
            json={
                "identifier": "dev_react@example.com",
                "password": VALID_PASSWORD,
                "device_fingerprint": "FP-SAME",
                "device_name": "PC-1-Updated",
            },
        )
        assert r4.status_code == 200
        assert r4.json()["device_license_key"] is not None

        # Same device row reactivated — not a duplicate
        dev = db_session.execute(
            select(Device).where(Device.device_fingerprint == "FP-SAME")
        ).scalar_one()
        assert str(dev.id) == dev_id
        assert dev.status == "active"


class TestDeviceHeartbeat:
    """POST /api/customer/device/heartbeat."""

    def test_heartbeat_updates_last_seen(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, max_devices=2)
        db_session.commit()

        reg = _register(api_client, email="dev_hb@example.com", phone="+1000000024")
        token = reg["access_token"]
        cid = reg["customer"]["id"]

        _upgrade_customer(api_client, cid)

        # Register device
        api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-HB", "device_name": "PC-HB"},
            headers=_auth_header(token),
        )

        # Send heartbeat
        r = api_client.post(
            "/api/customer/device/heartbeat",
            json={
                "device_fingerprint": "FP-HB",
                "app_version": "1.1.0",
                "windows_version": "Windows 11 Pro",
            },
            headers=_auth_header(token),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "active"
        assert data["last_seen"] is not None
        assert data["license_status"] == "ACTIVE"

    def test_heartbeat_unknown_device(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="dev_hb_unk@example.com", phone="+1000000025")
        token = reg["access_token"]

        r = api_client.post(
            "/api/customer/device/heartbeat",
            json={"device_fingerprint": "UNKNOWN-FP"},
            headers=_auth_header(token),
        )
        assert r.status_code == 404


class TestDeviceRemoval:
    """DELETE /api/customer/device/{device_id}."""

    def test_remove_device(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, max_devices=2)
        db_session.commit()

        reg = _register(api_client, email="dev_rm@example.com", phone="+1000000026")
        token = reg["access_token"]
        cid = reg["customer"]["id"]

        _upgrade_customer(api_client, cid)

        # Register
        r1 = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-RM", "device_name": "PC-RM"},
            headers=_auth_header(token),
        )
        dev_id = r1.json()["device"]["id"]

        # Remove
        r2 = api_client.delete(f"/api/customer/device/{dev_id}", headers=_auth_header(token))
        assert r2.status_code == 200
        assert r2.json()["status"] == "deactivated"

        # Verify it shows as deactivated in list
        r3 = api_client.get("/api/customer/devices", headers=_auth_header(token))
        assert r3.status_code == 200
        devices = r3.json()["devices"]
        assert len(devices) == 1
        assert devices[0]["status"] == "deactivated"

    def test_remove_device_then_register_new(self, api_client: TestClient, db_session: Session):
        """After deactivating a device, a new one can be registered (limit freed)."""
        _seed_product(db_session, max_devices=1)
        db_session.commit()

        reg = _register(api_client, email="dev_cycle@example.com", phone="+1000000027")
        token = reg["access_token"]
        cid = reg["customer"]["id"]

        _upgrade_customer(api_client, cid)

        # Register first device (limit=1)
        r1 = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-1", "device_name": "PC-1"},
            headers=_auth_header(token),
        )
        assert r1.status_code == 201

        # Second device fails (limit reached)
        r2 = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-2", "device_name": "PC-2"},
            headers=_auth_header(token),
        )
        assert r2.status_code == 409

        # Remove first device
        dev_id = r1.json()["device"]["id"]
        api_client.delete(f"/api/customer/device/{dev_id}", headers=_auth_header(token))

        # Now second device succeeds
        r3 = api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-2", "device_name": "PC-2"},
            headers=_auth_header(token),
        )
        assert r3.status_code == 201


class TestDeviceList:
    """GET /api/customer/devices."""

    def test_list_devices_free_customer(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        reg = _register(api_client, email="dev_list_free@example.com", phone="+1000000028")
        token = reg["access_token"]

        r = api_client.get("/api/customer/devices", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["devices"] == []
        assert data["max_devices"] == 1
        assert data["active_count"] == 0

    def test_list_devices_professional(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, max_devices=3)
        db_session.commit()

        reg = _register(api_client, email="dev_list_pro@example.com", phone="+1000000029")
        token = reg["access_token"]
        cid = reg["customer"]["id"]

        _upgrade_customer(api_client, cid)

        # Admin upgrade defaults seat_count=1 — grant the product's 3 seats
        from app.models.customer_entitlement import CustomerEntitlement
        ent = db_session.execute(
            select(CustomerEntitlement).where(CustomerEntitlement.customer_id == cid)
        ).scalar_one()
        ent.seat_count = 3
        db_session.commit()

        # Register 2 devices
        api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-L1", "device_name": "PC-L1"},
            headers=_auth_header(token),
        )
        api_client.post(
            "/api/customer/device/register",
            json={"device_fingerprint": "FP-L2", "device_name": "PC-L2"},
            headers=_auth_header(token),
        )

        r = api_client.get("/api/customer/devices", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert len(data["devices"]) == 2
        assert data["max_devices"] == 3
        assert data["active_count"] == 2
