"""Tests for device tombstones — admin removal permanently blocks a
fingerprint from re-registering until an admin unblocks it.

Covers:
    1. remove_device writes a tombstone and deletes the device row
    2. register_device rejects tombstoned fingerprints (even with
       allow_reactivate=True — a ban is not a soft delete)
    3. unblock_device_fingerprint clears the tombstone → registration works
    4. Admin API: DELETE device tombstones, list, unblock
    5. /sync surfaces a tombstoned device as status "removed" so the
       desktop signs itself out
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.admin import service as admin_service
from app.customer.device_service import is_device_blocked, register_device
from app.models.device import Device
from app.models.device_tombstone import DeviceTombstone

from tests.test_admin import _login as _admin_login
from tests.test_admin import _seed_data
from tests.test_purchase_flow import _auth_header, _setup_customer


# ── Service level ─────────────────────────────────────────────


class TestRemoveDeviceTombstone:
    def test_remove_writes_tombstone_and_deletes_device(self, db_session: Session):
        customer, lic, device = _seed_data(db_session)
        fp = device.device_fingerprint

        result = admin_service.remove_device(db_session, str(device.id))

        assert result["removed"] is True
        assert db_session.get(Device, device.id) is None
        ts = db_session.execute(
            select(DeviceTombstone).where(DeviceTombstone.device_fingerprint == fp)
        ).scalar_one_or_none()
        assert ts is not None
        assert ts.reason == "admin_remove"

    def test_remove_is_idempotent_on_tombstone(self, db_session: Session):
        """A second tombstone for the same fingerprint must not violate the unique constraint."""
        customer, lic, device = _seed_data(db_session)
        fp = device.device_fingerprint
        db_session.add(DeviceTombstone(device_fingerprint=fp, reason="admin_remove"))
        db_session.flush()

        admin_service.remove_device(db_session, str(device.id))

        count = db_session.execute(
            select(DeviceTombstone).where(DeviceTombstone.device_fingerprint == fp)
        ).scalars().all()
        assert len(count) == 1


class TestRegisterBlocked:
    def test_tombstoned_fingerprint_cannot_register(self, db_session: Session):
        customer, lic, device = _seed_data(db_session)
        fp = device.device_fingerprint
        admin_service.remove_device(db_session, str(device.id))

        with pytest.raises(ValueError, match="removed by an administrator"):
            register_device(db_session, customer.id, device_fingerprint=fp)

    def test_tombstone_blocks_even_with_allow_reactivate(self, db_session: Session):
        """Fresh credentials must not resurrect a banned device."""
        customer, lic, device = _seed_data(db_session)
        fp = device.device_fingerprint
        admin_service.remove_device(db_session, str(device.id))

        with pytest.raises(ValueError, match="removed by an administrator"):
            register_device(
                db_session, customer.id, device_fingerprint=fp, allow_reactivate=True
            )

    def test_unblock_allows_registration(self, db_session: Session):
        customer, lic, device = _seed_data(db_session)
        fp = device.device_fingerprint
        admin_service.remove_device(db_session, str(device.id))
        assert is_device_blocked(db_session, fp) is True

        admin_service.unblock_device_fingerprint(db_session, fp)
        assert is_device_blocked(db_session, fp) is False

        result = register_device(db_session, customer.id, device_fingerprint=fp)
        assert result["device"]["device_fingerprint"] == fp
        assert result["device"]["status"] == "active"

    def test_unblock_unknown_fingerprint_raises(self, db_session: Session):
        with pytest.raises(ValueError, match="No tombstone"):
            admin_service.unblock_device_fingerprint(db_session, "fp-nonexistent")


class TestListTombstones:
    def test_list_returns_blocked_fingerprints(self, db_session: Session):
        customer, lic, device = _seed_data(db_session)
        admin_service.remove_device(db_session, str(device.id))

        items = admin_service.list_device_tombstones(db_session)

        assert len(items) == 1
        assert items[0]["device_fingerprint"] == device.device_fingerprint
        assert items[0]["reason"] == "admin_remove"


# ── Admin API ─────────────────────────────────────────────────


class TestAdminTombstoneApi:
    def test_delete_device_creates_tombstone(self, api_client: TestClient, db_session: Session):
        customer, lic, device = _seed_data(db_session)
        fp = device.device_fingerprint
        _admin_login(api_client)

        resp = api_client.post(f"/admin/api/devices/{device.id}/remove")
        assert resp.status_code == 200, resp.text
        assert is_device_blocked(db_session, fp) is True

    def test_list_and_unblock_endpoints(self, api_client: TestClient, db_session: Session):
        customer, lic, device = _seed_data(db_session)
        fp = device.device_fingerprint
        _admin_login(api_client)
        api_client.post(f"/admin/api/devices/{device.id}/remove")

        resp = api_client.get("/admin/api/devices/tombstones")
        assert resp.status_code == 200
        assert any(t["device_fingerprint"] == fp for t in resp.json()["items"])

        resp = api_client.delete(f"/admin/api/devices/tombstones/{fp}")
        assert resp.status_code == 200
        assert is_device_blocked(db_session, fp) is False

    def test_unblock_unknown_returns_400(self, api_client: TestClient, db_session: Session):
        _admin_login(api_client)
        resp = api_client.delete("/admin/api/devices/tombstones/fp-nope")
        assert resp.status_code == 400


# ── Sync surfacing ────────────────────────────────────────────


class TestSyncSurfacesRemoved:
    def test_sync_returns_removed_status_for_tombstoned_device(
        self, api_client: TestClient, db_session: Session
    ):
        """A tombstoned device must appear in the sync payload with status
        'removed' so the desktop signs out instead of keeping its session."""
        token, cid = _setup_customer(
            api_client, email="tomb@example.com", phone="+2999000001"
        )
        fp = "fp-tombstone-sync-001"

        # First sync auto-registers the FREE device
        resp = api_client.get(
            "/api/customer/sync",
            params={"device_fingerprint": fp, "device_name": "Test PC"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200, resp.text
        assert any(d["device_fingerprint"] == fp for d in resp.json()["devices"])

        # Admin removes it → tombstone
        dev = db_session.execute(
            select(Device).where(Device.device_fingerprint == fp)
        ).scalar_one()
        admin_service.remove_device(db_session, str(dev.id))

        # Next sync surfaces the revoked status
        resp = api_client.get(
            "/api/customer/sync",
            params={"device_fingerprint": fp},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200, resp.text
        own = [d for d in resp.json()["devices"] if d["device_fingerprint"] == fp]
        assert len(own) == 1
        assert own[0]["status"] == "removed"
