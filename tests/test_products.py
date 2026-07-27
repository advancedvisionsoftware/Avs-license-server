"""Tests for the multi-product licensing platform (new architecture).

Covers: Product CRUD, product status, filtering, product stats,
product licenses/devices, dashboard analytics, and API endpoints.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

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
from app.models.device import Device
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.product import Product


# ── Helpers ─────────────────────────────────────────────────


def _seed_product(session: Session, **kwargs) -> Product:
    """Create and return a product with sensible defaults."""
    defaults = dict(
        name="AVS PC Optimizer",
        internal_code="AVS_PCOPT",
        short_name="Optimizer",
        display_name="PC Optimizer",
        description="Optimize your PC",
        category="Utility",
        product_type="software",
        edition="Standard",
        current_version="1.0.0",
        minimum_version="0.9.0",
        latest_version="1.2.0",
        force_upgrade_version="0.8.0",
        platform="Windows",
        download_url="https://downloads.avsshield.com/optimizer/setup.exe",
        website="https://avs.example.com/pcopt",
        support_email="support@avs.example.com",
        icon="/icons/pcopt.png",
        status="active",
        sort_order=0,
        is_free=True,
        supports_trial=False,
        supports_subscription=True,
    )
    defaults.update(kwargs)
    p = Product(**defaults)
    session.add(p)
    session.flush()
    return p


def _seed_customer(session: Session, email: str = "test@example.com", phone: str = "+12025550001") -> CustomerAccount:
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


def _seed_license_for_product(
    session: Session,
    product: Product,
    customer: CustomerAccount | None = None,
    *,
    license_key: str = "AVS-PROD-0001",
    status: str = LicenseStatus.ACTIVE.value,
) -> EntitlementLicense:
    if customer is None:
        unique = uuid.uuid4().hex[:8]
        customer = _seed_customer(session, email=f"test-{unique}@example.com", phone=f"+1202555{unique[:5]}")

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

    lic = EntitlementLicense(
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
    session.add(lic)
    session.flush()
    return lic


def _seed_device(session: Session, lic: EntitlementLicense, **kwargs) -> Device:
    now = datetime.now(timezone.utc)
    defaults = dict(
        license_id=lic.id,
        device_fingerprint="fp-prod-test-001",
        device_name="Test PC",
        windows_version="Windows 11",
        app_version="1.0.0",
        activated_at=now - timedelta(days=5),
        last_seen=now,
        status="active",
    )
    defaults.update(kwargs)
    dev = Device(**defaults)
    session.add(dev)
    session.flush()
    return dev


def _login(client: TestClient) -> None:
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=False,
    )


# ── Product CRUD ────────────────────────────────────────────


def test_create_product(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.post(
        "/admin/api/products",
        data={
            "name": "AVS Cleaner",
            "internal_code": "AVS_CLEAN",
            "display_name": "Cleaner Pro",
            "description": "Clean your PC",
            "current_version": "2.0.0",
            "minimum_version": "1.5.0",
            "latest_version": "2.1.0",
            "force_upgrade_version": "1.0.0",
            "website": "https://avs.example.com/cleaner",
            "support_email": "support@avs.example.com",
            "icon": "/icons/cleaner.png",
            "status": "active",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "AVS Cleaner"
    assert data["internal_code"] == "AVS_CLEAN"
    assert data["status"] == "active"
    assert data["current_version"] == "2.0.0"


def test_create_product_duplicate_code(db_session: Session, api_client: TestClient):
    _seed_product(db_session, internal_code="AVS_DUP")
    db_session.commit()
    _login(api_client)
    resp = api_client.post(
        "/admin/api/products",
        data={"name": "Duplicate", "internal_code": "AVS_DUP", "status": "active"},
    )
    assert resp.status_code == 400
    assert "already exists" in resp.json()["detail"]


def test_create_product_invalid_status(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.post(
        "/admin/api/products",
        data={"name": "Bad Product", "internal_code": "AVS_BAD", "status": "unknown"},
    )
    assert resp.status_code == 400
    assert "Invalid status" in resp.json()["detail"]


def test_list_products(db_session: Session, api_client: TestClient):
    _seed_product(db_session, name="Product A", internal_code="AVS_A")
    _seed_product(db_session, name="Product B", internal_code="AVS_B", status="beta")
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/products")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 2
    assert len(data["items"]) == 2


def test_list_products_search(db_session: Session, api_client: TestClient):
    _seed_product(db_session, name="AVS Cleaner", internal_code="AVS_CLEAN")
    _seed_product(db_session, name="AVS Optimizer", internal_code="AVS_OPT")
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/products?search=Clean")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["name"] == "AVS Cleaner"


def test_list_products_filter_status(db_session: Session, api_client: TestClient):
    _seed_product(db_session, name="Active One", internal_code="AVS_A1", status="active")
    _seed_product(db_session, name="Beta One", internal_code="AVS_B1", status="beta")
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/products?status=beta")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["status"] == "beta"


def test_get_product(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/products/{p.id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == p.id
    assert data["name"] == "AVS PC Optimizer"


def test_get_product_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/api/products/9999")
    assert resp.status_code == 404


def test_update_product(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    db_session.commit()
    _login(api_client)
    resp = api_client.put(
        f"/admin/api/products/{p.id}",
        data={"name": "Updated Name", "status": "beta"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "Updated Name"
    assert data["status"] == "beta"


def test_update_product_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/products/9999", data={"name": "X"})
    assert resp.status_code == 404


def test_delete_product(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    db_session.commit()
    _login(api_client)
    resp = api_client.delete(f"/admin/api/products/{p.id}")
    assert resp.status_code == 200
    assert resp.json()["success"] is True


def test_delete_product_with_licenses_fails(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    _seed_license_for_product(db_session, p, license_key="AVS-DL-001")
    db_session.commit()
    _login(api_client)
    resp = api_client.delete(f"/admin/api/products/{p.id}")
    assert resp.status_code == 409


def test_delete_product_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.delete("/admin/api/products/9999")
    assert resp.status_code == 404


# ── Product Stats & Sub-resources ───────────────────────────


def test_product_stats(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    lic = _seed_license_for_product(db_session, p, license_key="AVS-STAT-001")
    _seed_device(db_session, lic, device_fingerprint="fp-stat-001")
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/products/{p.id}/stats")
    assert resp.status_code == 200
    data = resp.json()
    assert data["licenses"] == 1
    assert data["devices"] == 1
    assert data["customers"] == 1


def test_product_stats_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/api/products/9999/stats")
    assert resp.status_code == 404


def test_product_licenses(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    _seed_license_for_product(db_session, p, license_key="AVS-PL-001")
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/products/{p.id}/licenses")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["license_key"] == "AVS-PL-001"


def test_product_devices(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    lic = _seed_license_for_product(db_session, p, license_key="AVS-PD-001")
    _seed_device(db_session, lic, device_fingerprint="fp-prod-dev-001")
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/products/{p.id}/devices")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["device_fingerprint"] == "fp-prod-dev-001"


# ── Product Dashboard & Analytics ───────────────────────────


def test_product_dashboard_stats(db_session: Session, api_client: TestClient):
    _seed_product(db_session, name="A", internal_code="AVS_DA")
    _seed_product(db_session, name="B", internal_code="AVS_DB", status="beta")
    _seed_product(db_session, name="C", internal_code="AVS_DC", status="retired")
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/products/dashboard")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_products"] == 3
    assert data["active_products"] == 1


def test_product_analytics(db_session: Session, api_client: TestClient):
    p1 = _seed_product(db_session, name="Product X", internal_code="AVS_X")
    p2 = _seed_product(db_session, name="Product Y", internal_code="AVS_Y")
    _seed_license_for_product(db_session, p1, license_key="AVS-AX-001")
    _seed_license_for_product(db_session, p1, license_key="AVS-AX-002")
    _seed_license_for_product(db_session, p2, license_key="AVS-AY-001")
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/products/analytics")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["licenses_by_product"]) == 2
    top = data["top_product"]
    assert top["label"] == "Product X"
    assert top["count"] == 2


# ── Auth Protection ─────────────────────────────────────────


def test_product_api_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.get("/admin/api/products")
    assert resp.status_code == 401


def test_product_create_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.post("/admin/api/products", data={"name": "X", "internal_code": "X", "status": "active"})
    assert resp.status_code == 401


# ── HTML Pages ──────────────────────────────────────────────


def test_products_page_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.get("/admin/products", follow_redirects=False)
    assert resp.status_code == 302
    assert "/admin/login" in resp.headers["location"]


def test_products_page_loads(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/products")
    assert resp.status_code == 200
    assert "Products" in resp.text


def test_product_detail_page_loads(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/products/{p.id}")
    assert resp.status_code == 200
