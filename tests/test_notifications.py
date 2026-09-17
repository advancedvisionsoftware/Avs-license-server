"""Tests for the centralized device-notification system.

Covers:
- GET /api/customer/sync — pending notifications delivered to devices
- Plan targeting (FREE / PROFESSIONAL / ALL)
- One-shot vs recurring (weekly) delivery cadence
- POST /api/customer/device/notifications/ack — delivery acknowledgement
- Inactive / expired campaigns are not delivered
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.notification import DeviceNotificationDelivery, Notification
from app.models.product import Product, ProductDownload

VALID_PASSWORD = "TestPass123!"


# ── Helpers ───────────────────────────────────────────────────


def _register(client: TestClient, *, email: str, phone: str) -> dict:
    r = client.post(
        "/api/customer/auth/register",
        json={
            "first_name": "Notif",
            "last_name": "Test",
            "email": email,
            "phone_number": phone,
            "password": VALID_PASSWORD,
            "confirm_password": VALID_PASSWORD,
        },
    )
    assert r.status_code == 201, f"Register failed: {r.status_code} {r.text}"
    return r.json()


def _auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _admin_login(client: TestClient):
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
    )


def _seed_product(db: Session, *, max_devices: int = 3) -> Product:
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


def _upgrade_customer(client: TestClient, customer_id: str):
    _admin_login(client)
    r = client.post(f"/admin/api/customers/{customer_id}/upgrade")
    assert r.status_code == 200, f"Upgrade failed: {r.status_code} {r.text}"


def _make_notification(
    db: Session,
    *,
    title: str = "Test",
    body: str = "Hello",
    target_plan: str = "ALL",
    recurrence_days: int | None = None,
    active: bool = True,
) -> Notification:
    n = Notification(
        title=title,
        body=body,
        kind="broadcast",
        target_plan=target_plan,
        recurrence_days=recurrence_days,
        active=active,
    )
    db.add(n)
    db.commit()
    return n


def _sync_with_device(client: TestClient, token: str, fingerprint: str) -> dict:
    r = client.get(
        f"/api/customer/sync?device_fingerprint={fingerprint}&device_name=TestPC",
        headers=_auth_header(token),
    )
    assert r.status_code == 200, f"Sync failed: {r.status_code} {r.text}"
    return r.json()


# ── Delivery via sync ─────────────────────────────────────────


class TestSyncNotificationDelivery:
    """Notifications reach devices through the sync endpoint."""

    def test_free_device_gets_seeded_weekly_reminder(
        self, api_client: TestClient, db_session: Session
    ):
        """The migration-seeded weekly upgrade reminder reaches FREE devices."""
        reg = _register(api_client, email="notif_free@example.com", phone="+1000000040")
        token = reg["access_token"]

        data = _sync_with_device(api_client, token, "FP-NOTIF-1")
        titles = [n["title"] for n in data["notifications"]]
        assert "Upgrade to Professional" in titles

    def test_one_shot_delivered_once(
        self, api_client: TestClient, db_session: Session
    ):
        reg = _register(api_client, email="notif_once@example.com", phone="+1000000041")
        token = reg["access_token"]
        _make_notification(db_session, title="OneShot", target_plan="ALL")

        d1 = _sync_with_device(api_client, token, "FP-NOTIF-2")
        assert "OneShot" in [n["title"] for n in d1["notifications"]]

        # Second sync — already delivered, not sent again
        d2 = _sync_with_device(api_client, token, "FP-NOTIF-2")
        assert "OneShot" not in [n["title"] for n in d2["notifications"]]

    def test_recurring_redelivers_after_window(
        self, api_client: TestClient, db_session: Session
    ):
        reg = _register(api_client, email="notif_rec@example.com", phone="+1000000042")
        token = reg["access_token"]
        n = _make_notification(
            db_session, title="Weekly", target_plan="ALL", recurrence_days=7
        )

        d1 = _sync_with_device(api_client, token, "FP-NOTIF-3")
        assert "Weekly" in [x["title"] for x in d1["notifications"]]

        # Still inside the 7-day window — not re-sent
        d2 = _sync_with_device(api_client, token, "FP-NOTIF-3")
        assert "Weekly" not in [x["title"] for x in d2["notifications"]]

        # Backdate the delivery 8 days — eligible again
        device = db_session.execute(
            select(Device).where(Device.device_fingerprint == "FP-NOTIF-3")
        ).scalar_one()
        delivery = db_session.execute(
            select(DeviceNotificationDelivery).where(
                DeviceNotificationDelivery.device_id == device.id,
                DeviceNotificationDelivery.notification_id == n.id,
            )
        ).scalar_one()
        delivery.delivered_at = datetime.now(dt_timezone.utc) - timedelta(days=8)
        db_session.commit()

        d3 = _sync_with_device(api_client, token, "FP-NOTIF-3")
        assert "Weekly" in [x["title"] for x in d3["notifications"]]

    def test_inactive_not_delivered(
        self, api_client: TestClient, db_session: Session
    ):
        reg = _register(api_client, email="notif_ina@example.com", phone="+1000000043")
        token = reg["access_token"]
        _make_notification(db_session, title="Disabled", target_plan="ALL", active=False)

        data = _sync_with_device(api_client, token, "FP-NOTIF-4")
        assert "Disabled" not in [n["title"] for n in data["notifications"]]


# ── Plan targeting ────────────────────────────────────────────


class TestNotificationTargeting:
    """FREE / PROFESSIONAL / ALL segmentation."""

    def test_free_only_not_sent_to_pro(
        self, api_client: TestClient, db_session: Session
    ):
        _seed_product(db_session)
        db_session.commit()
        reg = _register(api_client, email="notif_pro@example.com", phone="+1000000044")
        token = reg["access_token"]
        cid = reg["customer"]["id"]
        _upgrade_customer(api_client, cid)

        _make_notification(db_session, title="FreeOnly", target_plan="FREE")

        data = _sync_with_device(api_client, token, "FP-NOTIF-5")
        assert "FreeOnly" not in [n["title"] for n in data["notifications"]]

    def test_pro_only_not_sent_to_free(
        self, api_client: TestClient, db_session: Session
    ):
        reg = _register(api_client, email="notif_free2@example.com", phone="+1000000045")
        token = reg["access_token"]

        _make_notification(db_session, title="ProOnly", target_plan="PROFESSIONAL")

        data = _sync_with_device(api_client, token, "FP-NOTIF-6")
        assert "ProOnly" not in [n["title"] for n in data["notifications"]]

    def test_pro_only_sent_to_pro(
        self, api_client: TestClient, db_session: Session
    ):
        _seed_product(db_session)
        db_session.commit()
        reg = _register(api_client, email="notif_pro2@example.com", phone="+1000000046")
        token = reg["access_token"]
        cid = reg["customer"]["id"]
        _upgrade_customer(api_client, cid)

        _make_notification(db_session, title="ProMsg", target_plan="PROFESSIONAL")

        data = _sync_with_device(api_client, token, "FP-NOTIF-7")
        assert "ProMsg" in [n["title"] for n in data["notifications"]]


# ── Ack endpoint ──────────────────────────────────────────────


class TestNotificationAck:
    """POST /api/customer/device/notifications/ack."""

    def test_ack_marks_delivery(
        self, api_client: TestClient, db_session: Session
    ):
        reg = _register(api_client, email="notif_ack@example.com", phone="+1000000047")
        token = reg["access_token"]
        n = _make_notification(db_session, title="AckMe", target_plan="ALL")

        data = _sync_with_device(api_client, token, "FP-NOTIF-8")
        delivered = [x for x in data["notifications"] if x["title"] == "AckMe"]
        assert len(delivered) == 1

        r = api_client.post(
            "/api/customer/device/notifications/ack",
            json={
                "device_fingerprint": "FP-NOTIF-8",
                "notification_id": n.id,
                "action": "clicked",
            },
            headers=_auth_header(token),
        )
        assert r.status_code == 200
        assert r.json()["acked"] is True

        device = db_session.execute(
            select(Device).where(Device.device_fingerprint == "FP-NOTIF-8")
        ).scalar_one()
        delivery = db_session.execute(
            select(DeviceNotificationDelivery).where(
                DeviceNotificationDelivery.device_id == device.id,
                DeviceNotificationDelivery.notification_id == n.id,
            )
        ).scalar_one()
        assert delivery.acked_at is not None
        assert delivery.action == "clicked"

    def test_ack_unknown_device_404(
        self, api_client: TestClient, db_session: Session
    ):
        reg = _register(api_client, email="notif_ack2@example.com", phone="+1000000048")
        token = reg["access_token"]

        r = api_client.post(
            "/api/customer/device/notifications/ack",
            json={
                "device_fingerprint": "FP-NOPE",
                "notification_id": 1,
                "action": "shown",
            },
            headers=_auth_header(token),
        )
        assert r.status_code == 404

    def test_ack_invalid_action_400(
        self, api_client: TestClient, db_session: Session
    ):
        reg = _register(api_client, email="notif_ack3@example.com", phone="+1000000049")
        token = reg["access_token"]
        _sync_with_device(api_client, token, "FP-NOTIF-9")

        r = api_client.post(
            "/api/customer/device/notifications/ack",
            json={
                "device_fingerprint": "FP-NOTIF-9",
                "notification_id": 1,
                "action": "bogus",
            },
            headers=_auth_header(token),
        )
        assert r.status_code == 400
