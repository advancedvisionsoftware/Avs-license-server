"""Tests for extended Admin Portal APIs.

Covers: customer management (update/suspend/activate/delete/restore),
license management (generate/suspend/resume/revoke/refresh/regenerate/extend/shorten/change-expiry),
subscription management (downgrade/renew/extend/expire/cancel),
orders (list/get/manual/refund/cancel/export),
device management (rename/disable/enable/force-logout/refresh-sync/activity),
enhanced dashboard, and bulk operations.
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
from app.models.order import Order, OrderStatus, PaymentProvider
from app.models.product import Product


# ── Helpers ──────────────────────────────────────────────────


def _seed_product(session: Session, code: str = "AVS_EXT_TEST") -> Product:
    product = Product(name="AVS PC Optimizer", internal_code=code, status="active")
    session.add(product)
    session.flush()
    return product


def _seed_customer(
    session: Session,
    email: str = "ext-test@example.com",
    phone: str = "+12025551234",
    status: str = AccountStatus.ACTIVE.value,
) -> CustomerAccount:
    # Ensure unique phone per customer to satisfy UNIQUE constraint
    import random
    unique_phone = f"+1{random.randint(2000000000, 9999999999)}"
    customer = CustomerAccount(
        id=str(uuid.uuid4()),
        email=email,
        phone_number=unique_phone,
        password_hash="$2b$12$dummyhash",
        first_name="Ext",
        last_name="Tester",
        account_status=status,
        role="CUSTOMER",
        email_verified=True,
    )
    session.add(customer)
    session.flush()
    return customer


def _seed_subscription(
    session: Session,
    customer_id: str,
    plan: str = SubscriptionPlan.PROFESSIONAL.value,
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


def _seed_entitlement(
    session: Session,
    customer_id: str,
    product_id: int,
    edition: str = Edition.PROFESSIONAL.value,
    activation_type: str = ActivationType.LIFETIME.value,
) -> CustomerEntitlement:
    ent = CustomerEntitlement(
        customer_id=customer_id,
        product_id=product_id,
        edition=edition,
        status=EntitlementStatus.ACTIVE.value,
        source=EntitlementSource.ADMIN.value,
        activation_type=activation_type,
    )
    session.add(ent)
    session.flush()
    return ent


def _seed_license(
    session: Session,
    customer_id: str,
    entitlement_id: int,
    product_id: int,
    key: str = "AVS-EXT-0001",
    status: str = LicenseStatus.ACTIVE.value,
    expires_at: datetime | None = None,
) -> EntitlementLicense:
    lic = EntitlementLicense(
        uuid=str(uuid.uuid4()),
        license_key=key,
        customer_id=customer_id,
        entitlement_id=entitlement_id,
        product_id=product_id,
        edition=Edition.PROFESSIONAL.value,
        status=status,
        activation_type=ActivationType.LIFETIME.value,
        issued_at=datetime.now(timezone.utc),
        expires_at=expires_at,
        signature="dummy-sig",
    )
    session.add(lic)
    session.flush()
    return lic


def _seed_device(
    session: Session,
    license_id: int,
    name: str = "Test PC",
    fingerprint: str = "fp-ext-001",
    status: str = "active",
) -> Device:
    dev = Device(
        license_id=license_id,
        device_fingerprint=fingerprint,
        device_name=name,
        windows_version="Windows 11",
        app_version="1.0.0",
        activated_at=datetime.now(timezone.utc) - timedelta(days=10),
        last_seen=datetime.now(timezone.utc),
        status=status,
    )
    session.add(dev)
    session.flush()
    return dev


def _seed_order(
    session: Session,
    customer_id: str,
    product_id: int,
    amount: float = 39.99,
    status: str = OrderStatus.COMPLETED.value,
) -> Order:
    order = Order(
        uuid=str(uuid.uuid4()),
        customer_id=customer_id,
        product_id=product_id,
        amount=amount,
        currency="USD",
        payment_provider=PaymentProvider.MANUAL.value,
        status=status,
        invoice_number="INV-EXT-001",
    )
    session.add(order)
    session.flush()
    return order


def _full_setup(session: Session) -> tuple[CustomerAccount, Product, CustomerEntitlement, EntitlementLicense, Device]:
    """Seed full customer with subscription, entitlement, license, device."""
    product = _seed_product(session)
    customer = _seed_customer(session)
    _seed_subscription(session, customer.id)
    ent = _seed_entitlement(session, customer.id, product.id)
    lic = _seed_license(session, customer.id, ent.id, product.id)
    dev = _seed_device(session, lic.id)
    session.commit()
    return customer, product, ent, lic, dev


def _login(client: TestClient) -> None:
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=False,
    )


# ══════════════════════════════════════════════════════════════════════════════
# Module 1: Customer Management — Extended APIs
# ══════════════════════════════════════════════════════════════════════════════


class TestCustomerUpdate:
    """PUT /admin/api/customers/{customer_id}"""

    def test_update_name(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        db_session.commit()
        _login(api_client)
        resp = api_client.put(
            f"/admin/api/customers/{customer.id}",
            data={"first_name": "Updated", "last_name": "Name"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True

    def test_update_email(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        db_session.commit()
        _login(api_client)
        resp = api_client.put(
            f"/admin/api/customers/{customer.id}",
            data={"email": "new-email@example.com"},
        )
        assert resp.status_code == 200

    def test_update_not_found(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.put(
            "/admin/api/customers/nonexistent-id",
            data={"first_name": "Test"},
        )
        assert resp.status_code == 404

    def test_unauthenticated(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        db_session.commit()
        resp = api_client.put(
            f"/admin/api/customers/{customer.id}",
            data={"first_name": "Test"},
        )
        assert resp.status_code == 401


class TestCustomerSuspend:
    """POST /admin/api/customers/{customer_id}/suspend"""

    def test_suspend_customer(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        db_session.commit()
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/customers/{customer.id}/suspend",
            data={"reason": "test suspension"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True

    def test_suspend_not_found(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.post("/admin/api/customers/nonexistent/suspend")
        assert resp.status_code == 404


class TestCustomerActivate:
    """POST /admin/api/customers/{customer_id}/activate"""

    def test_activate_customer(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session, status=AccountStatus.SUSPENDED.value)
        db_session.commit()
        _login(api_client)
        resp = api_client.post(f"/admin/api/customers/{customer.id}/activate")
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestCustomerDelete:
    """DELETE /admin/api/customers/{customer_id}"""

    def test_delete_customer(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        db_session.commit()
        _login(api_client)
        resp = api_client.request(
            "DELETE",
            f"/admin/api/customers/{customer.id}",
            data={"reason": "test delete"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True

    def test_delete_not_found(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.request("DELETE", "/admin/api/customers/nonexistent")
        assert resp.status_code == 404


class TestCustomerRestore:
    """POST /admin/api/customers/{customer_id}/restore"""

    def test_restore_customer(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session, status=AccountStatus.DELETED.value)
        db_session.commit()
        _login(api_client)
        resp = api_client.post(f"/admin/api/customers/{customer.id}/restore")
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestCustomerAuditHistory:
    """GET /admin/api/customers/{customer_id}/audit-history"""

    def test_get_audit_history(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        log = AuditLog(
            action="admin.test",
            entity_type="customer",
            entity_id=customer.id,
            description="Test audit entry",
        )
        db_session.add(log)
        db_session.commit()
        _login(api_client)
        resp = api_client.get(f"/admin/api/customers/{customer.id}/audit-history")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        assert len(data) >= 1


class TestCustomerSubscriptions:
    """GET /admin/api/customers/{customer_id}/subscriptions"""

    def test_get_subscriptions(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        _seed_subscription(db_session, customer.id)
        db_session.commit()
        _login(api_client)
        resp = api_client.get(f"/admin/api/customers/{customer.id}/subscriptions")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        assert len(data) >= 1

    def test_subscriptions_not_found(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.get("/admin/api/customers/nonexistent/subscriptions")
        assert resp.status_code == 404


class TestCustomerOrders:
    """GET /admin/api/customers/{customer_id}/orders"""

    def test_get_orders(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        product = _seed_product(db_session)
        _seed_order(db_session, customer.id, product.id)
        db_session.commit()
        _login(api_client)
        resp = api_client.get(f"/admin/api/customers/{customer.id}/orders")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        assert len(data) >= 1


# ══════════════════════════════════════════════════════════════════════════════
# Module 2: License Management — Extended APIs
# ══════════════════════════════════════════════════════════════════════════════


class TestLicenseSuspend:
    """POST /admin/api/licenses/{license_id}/suspend"""

    def test_suspend_license(self, db_session: Session, api_client: TestClient):
        _, _, ent, lic, _ = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/licenses/{lic.id}/suspend",
            data={"reason": "test"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True

    def test_suspend_not_found(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.post("/admin/api/licenses/99999/suspend")
        assert resp.status_code == 400


class TestLicenseResume:
    """POST /admin/api/licenses/{license_id}/resume"""

    def test_resume_license(self, db_session: Session, api_client: TestClient):
        _, _, ent, lic, _ = _full_setup(db_session)
        lic.status = LicenseStatus.SUSPENDED.value
        db_session.flush()
        db_session.commit()
        _login(api_client)
        resp = api_client.post(f"/admin/api/licenses/{lic.id}/resume")
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestLicenseRevoke:
    """POST /admin/api/licenses/{license_id}/revoke"""

    def test_revoke_license(self, db_session: Session, api_client: TestClient):
        _, _, ent, lic, _ = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/licenses/{lic.id}/revoke",
            data={"reason": "test revoke"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestLicenseRefresh:
    """POST /admin/api/licenses/{license_id}/refresh"""

    def test_refresh_license(self, db_session: Session, api_client: TestClient):
        _, _, ent, lic, _ = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(f"/admin/api/licenses/{lic.id}/refresh")
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestLicenseRegenerate:
    """POST /admin/api/licenses/{license_id}/regenerate"""

    def test_regenerate_license(self, db_session: Session, api_client: TestClient):
        _, _, ent, lic, _ = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(f"/admin/api/licenses/{lic.id}/regenerate")
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestLicenseExtend:
    """POST /admin/api/licenses/{license_id}/extend"""

    def test_extend_license(self, db_session: Session, api_client: TestClient):
        _, _, ent, lic, _ = _full_setup(db_session)
        lic.expires_at = datetime.now(timezone.utc) + timedelta(days=30)
        db_session.flush()
        db_session.commit()
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/licenses/{lic.id}/extend",
            data={"days": "60"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestLicenseShorten:
    """POST /admin/api/licenses/{license_id}/shorten"""

    def test_shorten_license(self, db_session: Session, api_client: TestClient):
        _, _, ent, lic, _ = _full_setup(db_session)
        lic.expires_at = datetime.now(timezone.utc) + timedelta(days=90)
        db_session.flush()
        db_session.commit()
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/licenses/{lic.id}/shorten",
            data={"days": "30"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestLicenseChangeExpiry:
    """PUT /admin/api/licenses/{license_id}/change-expiry"""

    def test_change_expiry(self, db_session: Session, api_client: TestClient):
        _, _, ent, lic, _ = _full_setup(db_session)
        db_session.commit()
        _login(api_client)
        new_expiry = (datetime.now(timezone.utc) + timedelta(days=365)).isoformat()
        resp = api_client.put(
            f"/admin/api/licenses/{lic.id}/change-expiry",
            data={"expires_at": new_expiry},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True

    def test_change_expiry_to_none(self, db_session: Session, api_client: TestClient):
        _, _, ent, lic, _ = _full_setup(db_session)
        lic.expires_at = datetime.now(timezone.utc) + timedelta(days=30)
        db_session.flush()
        db_session.commit()
        _login(api_client)
        resp = api_client.put(
            f"/admin/api/licenses/{lic.id}/change-expiry",
            data={"expires_at": "none"},
        )
        assert resp.status_code == 200


# ══════════════════════════════════════════════════════════════════════════════
# Module 3: Subscription Management — Extended APIs
# ══════════════════════════════════════════════════════════════════════════════


class TestSubscriptionDowngrade:
    """POST /admin/api/subscriptions/{customer_id}/downgrade"""

    def test_downgrade(self, db_session: Session, api_client: TestClient):
        customer, product, ent, lic, _ = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/subscriptions/{customer.id}/downgrade",
            data={"reason": "test downgrade"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestSubscriptionRenew:
    """POST /admin/api/subscriptions/{customer_id}/renew"""

    def test_renew(self, db_session: Session, api_client: TestClient):
        customer, _, _, _, _ = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/subscriptions/{customer.id}/renew",
            data={"duration_days": "365"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestSubscriptionExtend:
    """POST /admin/api/subscriptions/{customer_id}/extend"""

    def test_extend(self, db_session: Session, api_client: TestClient):
        customer, _, _, _, _ = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/subscriptions/{customer.id}/extend",
            data={"days": "30"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestSubscriptionExpire:
    """POST /admin/api/subscriptions/{customer_id}/expire"""

    def test_expire(self, db_session: Session, api_client: TestClient):
        customer, _, _, _, _ = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(f"/admin/api/subscriptions/{customer.id}/expire")
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestSubscriptionCancel:
    """POST /admin/api/subscriptions/{customer_id}/cancel"""

    def test_cancel(self, db_session: Session, api_client: TestClient):
        customer, _, _, _, _ = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/subscriptions/{customer.id}/cancel",
            data={"reason": "test cancel"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


# ══════════════════════════════════════════════════════════════════════════════
# Module 4: Orders — APIs
# ══════════════════════════════════════════════════════════════════════════════


class TestOrderList:
    """GET /admin/api/orders"""

    def test_list_orders(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        product = _seed_product(db_session)
        _seed_order(db_session, customer.id, product.id)
        db_session.commit()
        _login(api_client)
        resp = api_client.get("/admin/api/orders")
        assert resp.status_code == 200
        data = resp.json()
        assert "items" in data
        assert "total" in data
        assert len(data["items"]) >= 1

    def test_list_orders_empty(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.get("/admin/api/orders")
        assert resp.status_code == 200
        assert resp.json()["total"] == 0

    def test_list_orders_filter_status(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        product = _seed_product(db_session)
        _seed_order(db_session, customer.id, product.id, status=OrderStatus.COMPLETED.value)
        _seed_order(db_session, customer.id, product.id, status=OrderStatus.PENDING.value)
        db_session.commit()
        _login(api_client)
        resp = api_client.get("/admin/api/orders?status=COMPLETED")
        assert resp.status_code == 200
        data = resp.json()
        assert all(o["status"] == "COMPLETED" for o in data["items"])


class TestOrderGet:
    """GET /admin/api/orders/{order_id}"""

    def test_get_order(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        product = _seed_product(db_session)
        order = _seed_order(db_session, customer.id, product.id)
        db_session.commit()
        _login(api_client)
        resp = api_client.get(f"/admin/api/orders/{order.id}")
        assert resp.status_code == 200
        assert resp.json()["id"] == order.id

    def test_get_order_not_found(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.get("/admin/api/orders/99999")
        assert resp.status_code == 404


class TestOrderManual:
    """POST /admin/api/orders/manual"""

    def test_create_manual_order(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        product = _seed_product(db_session)
        _seed_subscription(db_session, customer.id)
        _seed_entitlement(db_session, customer.id, product.id)
        db_session.commit()
        _login(api_client)
        resp = api_client.post(
            "/admin/api/orders/manual",
            data={
                "customer_id": customer.id,
                "product_id": str(product.id),
                "amount": "39.99",
                "currency": "USD",
                "generate_license": "false",
            },
        )
        assert resp.status_code == 201
        assert resp.json()["success"] is True

    def test_create_manual_order_bad_customer(self, db_session: Session, api_client: TestClient):
        product = _seed_product(db_session)
        db_session.commit()
        _login(api_client)
        resp = api_client.post(
            "/admin/api/orders/manual",
            data={
                "customer_id": "nonexistent",
                "product_id": str(product.id),
                "amount": "39.99",
            },
        )
        assert resp.status_code == 400


class TestOrderRefund:
    """POST /admin/api/orders/{order_id}/refund"""

    def test_refund_order(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        product = _seed_product(db_session)
        order = _seed_order(db_session, customer.id, product.id, status=OrderStatus.COMPLETED.value)
        db_session.commit()
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/orders/{order.id}/refund",
            data={"reason": "test refund"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestOrderCancel:
    """POST /admin/api/orders/{order_id}/cancel"""

    def test_cancel_order(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        product = _seed_product(db_session)
        order = _seed_order(db_session, customer.id, product.id, status=OrderStatus.PENDING.value)
        db_session.commit()
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/orders/{order.id}/cancel",
            data={"reason": "test cancel"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestOrderExport:
    """GET /admin/api/orders/export"""

    def test_export_csv(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        product = _seed_product(db_session)
        _seed_order(db_session, customer.id, product.id)
        db_session.commit()
        _login(api_client)
        resp = api_client.get("/admin/api/orders/export")
        assert resp.status_code == 200
        assert "text/csv" in resp.headers.get("content-type", "")


class TestOrdersPage:
    """GET /admin/orders — HTML page"""

    def test_orders_page(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.get("/admin/orders")
        assert resp.status_code == 200

    def test_orders_page_unauth(self, api_client: TestClient):
        resp = api_client.get("/admin/orders", follow_redirects=False)
        assert resp.status_code == 302


# ══════════════════════════════════════════════════════════════════════════════
# Module 5: Device Management — Extended APIs
# ══════════════════════════════════════════════════════════════════════════════


class TestDeviceRename:
    """PUT /admin/api/devices/{device_id}/rename"""

    def test_rename_device(self, db_session: Session, api_client: TestClient):
        _, _, _, lic, dev = _full_setup(db_session)
        _login(api_client)
        resp = api_client.put(
            f"/admin/api/devices/{dev.id}/rename",
            data={"new_name": "Renamed PC"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestDeviceDisable:
    """POST /admin/api/devices/{device_id}/disable"""

    def test_disable_device(self, db_session: Session, api_client: TestClient):
        _, _, _, lic, dev = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(
            f"/admin/api/devices/{dev.id}/disable",
            data={"reason": "test disable"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestDeviceEnable:
    """POST /admin/api/devices/{device_id}/enable"""

    def test_enable_device(self, db_session: Session, api_client: TestClient):
        _, _, _, lic, dev = _full_setup(db_session)
        dev.status = "disabled"
        db_session.flush()
        db_session.commit()
        _login(api_client)
        resp = api_client.post(f"/admin/api/devices/{dev.id}/enable")
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestDeviceForceLogout:
    """POST /admin/api/devices/{device_id}/force-logout"""

    def test_force_logout(self, db_session: Session, api_client: TestClient):
        _, _, _, lic, dev = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(f"/admin/api/devices/{dev.id}/force-logout")
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestDeviceRefreshSync:
    """POST /admin/api/devices/{device_id}/refresh-sync"""

    def test_refresh_sync(self, db_session: Session, api_client: TestClient):
        _, _, _, lic, dev = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(f"/admin/api/devices/{dev.id}/refresh-sync")
        assert resp.status_code == 200
        assert resp.json()["success"] is True


class TestDeviceActivity:
    """GET /admin/api/devices/{device_id}/activity"""

    def test_get_activity(self, db_session: Session, api_client: TestClient):
        _, _, _, lic, dev = _full_setup(db_session)
        log = AuditLog(
            action="device.login",
            entity_type="device",
            entity_id=str(dev.id),
            description="Device logged in",
            device_id=dev.id,
        )
        db_session.add(log)
        db_session.commit()
        _login(api_client)
        resp = api_client.get(f"/admin/api/devices/{dev.id}/activity")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)


# ══════════════════════════════════════════════════════════════════════════════
# Module 7: Enhanced Dashboard
# ══════════════════════════════════════════════════════════════════════════════


class TestEnhancedDashboard:
    """GET /admin/api/dashboard/enhanced"""

    def test_enhanced_dashboard(self, db_session: Session, api_client: TestClient):
        _full_setup(db_session)
        _login(api_client)
        resp = api_client.get("/admin/api/dashboard/enhanced")
        assert resp.status_code == 200
        data = resp.json()
        assert "total_customers" in data
        assert "total_licenses" in data
        assert "active_licenses" in data
        assert "total_devices" in data

    def test_enhanced_dashboard_unauth(self, api_client: TestClient):
        resp = api_client.get("/admin/api/dashboard/enhanced")
        assert resp.status_code == 401


# ══════════════════════════════════════════════════════════════════════════════
# Module 9: Bulk Operations
# ══════════════════════════════════════════════════════════════════════════════


class TestBulkSuspendCustomers:
    """POST /admin/api/bulk/customers/suspend"""

    def test_bulk_suspend(self, db_session: Session, api_client: TestClient):
        c1 = _seed_customer(db_session, email="bulk1@example.com")
        c2 = _seed_customer(db_session, email="bulk2@example.com")
        db_session.commit()
        _login(api_client)
        resp = api_client.post(
            "/admin/api/bulk/customers/suspend",
            data={"customer_ids": [c1.id, c2.id]},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["success"]) == 2


class TestBulkActivateCustomers:
    """POST /admin/api/bulk/customers/activate"""

    def test_bulk_activate(self, db_session: Session, api_client: TestClient):
        c1 = _seed_customer(db_session, email="bulk1@example.com", status=AccountStatus.SUSPENDED.value)
        c2 = _seed_customer(db_session, email="bulk2@example.com", status=AccountStatus.SUSPENDED.value)
        db_session.commit()
        _login(api_client)
        resp = api_client.post(
            "/admin/api/bulk/customers/activate",
            data={"customer_ids": [c1.id, c2.id]},
        )
        assert resp.status_code == 200
        assert len(resp.json()["success"]) == 2


class TestBulkDeleteCustomers:
    """POST /admin/api/bulk/customers/delete"""

    def test_bulk_delete(self, db_session: Session, api_client: TestClient):
        c1 = _seed_customer(db_session, email="bulk1@example.com")
        c2 = _seed_customer(db_session, email="bulk2@example.com")
        db_session.commit()
        _login(api_client)
        resp = api_client.post(
            "/admin/api/bulk/customers/delete",
            data={"customer_ids": [c1.id, c2.id], "reason": "bulk test"},
        )
        assert resp.status_code == 200
        assert len(resp.json()["success"]) == 2


class TestBulkExtendLicenses:
    """POST /admin/api/bulk/licenses/extend"""

    def test_bulk_extend(self, db_session: Session, api_client: TestClient):
        _, _, _, lic1, _ = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(
            "/admin/api/bulk/licenses/extend",
            data={"license_ids": [str(lic1.id)], "days": "30"},
        )
        assert resp.status_code == 200
        assert len(resp.json()["success"]) == 1


class TestBulkRevokeLicenses:
    """POST /admin/api/bulk/licenses/revoke"""

    def test_bulk_revoke(self, db_session: Session, api_client: TestClient):
        _, _, _, lic1, _ = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(
            "/admin/api/bulk/licenses/revoke",
            data={"license_ids": [str(lic1.id)], "reason": "bulk revoke"},
        )
        assert resp.status_code == 200
        assert len(resp.json()["success"]) == 1


class TestBulkRemoveDevices:
    """POST /admin/api/bulk/devices/remove"""

    def test_bulk_remove(self, db_session: Session, api_client: TestClient):
        _, _, _, lic, dev = _full_setup(db_session)
        _login(api_client)
        resp = api_client.post(
            "/admin/api/bulk/devices/remove",
            data={"device_ids": [str(dev.id)]},
        )
        assert resp.status_code == 200
        assert len(resp.json()["success"]) == 1


# ══════════════════════════════════════════════════════════════════════════════
# Audit Logging Verification
# ══════════════════════════════════════════════════════════════════════════════


class TestAuditLogging:
    """Verify that admin actions create audit log entries."""

    def test_suspend_creates_audit_log(self, db_session: Session, api_client: TestClient):
        customer = _seed_customer(db_session)
        db_session.commit()
        _login(api_client)
        api_client.post(
            f"/admin/api/customers/{customer.id}/suspend",
            data={"reason": "audit test"},
        )
        logs = db_session.query(AuditLog).filter(
            AuditLog.entity_id == customer.id,
            AuditLog.action == "admin.customer.suspend",
        ).all()
        assert len(logs) >= 1

    def test_revoke_creates_audit_log(self, db_session: Session, api_client: TestClient):
        _, _, _, lic, _ = _full_setup(db_session)
        _login(api_client)
        api_client.post(
            f"/admin/api/licenses/{lic.id}/revoke",
            data={"reason": "audit test"},
        )
        logs = db_session.query(AuditLog).filter(
            AuditLog.action == "admin.license.revoke",
        ).all()
        assert len(logs) >= 1
