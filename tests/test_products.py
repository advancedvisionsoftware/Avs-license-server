"""Tests for the multi-product licensing platform.

Covers: Product CRUD, product status, filtering, plan assignment,
license generation by product, SDK validation with product code,
wrong product activation, version enforcement, dashboard analytics,
and API endpoints.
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
from app.models.product import Product
from app.models.user import User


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


def _seed_plan(session: Session, product_id: int | None = None, **kwargs) -> LicensePlan:
    defaults = dict(
        name="Monthly Pro",
        duration_days=30,
        max_devices=2,
        is_active=True,
    )
    defaults.update(kwargs)
    if product_id is not None:
        defaults["product_id"] = product_id
    plan = LicensePlan(**defaults)
    session.add(plan)
    session.flush()
    return plan


def _seed_license(session: Session, user: User, plan: LicensePlan, product_id: int | None = None, **kwargs) -> License:
    now = datetime.now(timezone.utc)
    defaults = dict(
        license_key="AVS-PROD-0001",
        user_id=user.id,
        plan_id=plan.id,
        status="active",
        activation_date=now - timedelta(days=5),
        expiry_date=now + timedelta(days=25),
        grace_expiry=now + timedelta(days=32),
    )
    defaults.update(kwargs)
    if product_id is not None:
        defaults["product_id"] = product_id
    lic = License(**defaults)
    session.add(lic)
    session.flush()
    return lic


def _seed_device(session: Session, lic: License, **kwargs) -> Device:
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
    user = User(email="test@example.com", first_name="T", last_name="U")
    session = db_session
    session.add(user)
    session.flush()
    plan = _seed_plan(session, product_id=p.id)
    _seed_license(session, user, plan, product_id=p.id)
    session.commit()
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
    user = User(email="stat@example.com", first_name="S", last_name="U")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id)
    lic = _seed_license(db_session, user, plan, product_id=p.id)
    dev = _seed_device(db_session, lic)
    act = Activation(license_id=lic.id, device_id=dev.id, status="active")
    db_session.add(act)
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/products/{p.id}/stats")
    assert resp.status_code == 200
    data = resp.json()
    assert data["licenses"] == 1
    assert data["devices"] == 1
    assert data["activations"] == 1
    assert data["customers"] == 1


def test_product_stats_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/api/products/9999/stats")
    assert resp.status_code == 404


def test_product_plans(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    _seed_plan(db_session, product_id=p.id, name="Plan A")
    _seed_plan(db_session, product_id=p.id, name="Plan B")
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/products/{p.id}/plans")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    assert data[0]["product_id"] == p.id


def test_product_licenses(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    user = User(email="lic@example.com", first_name="L", last_name="U")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id)
    _seed_license(db_session, user, plan, product_id=p.id, license_key="AVS-PL-001")
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/products/{p.id}/licenses")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["license_key"] == "AVS-PL-001"


def test_product_devices(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    user = User(email="dev@example.com", first_name="D", last_name="U")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id)
    lic = _seed_license(db_session, user, plan, product_id=p.id)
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
    assert data["beta_products"] == 1
    assert data["retired_products"] == 1


def test_product_analytics(db_session: Session, api_client: TestClient):
    p1 = _seed_product(db_session, name="Product X", internal_code="AVS_X")
    p2 = _seed_product(db_session, name="Product Y", internal_code="AVS_Y")
    user = User(email="analytics@example.com", first_name="A", last_name="U")
    db_session.add(user)
    db_session.flush()
    plan1 = _seed_plan(db_session, product_id=p1.id, name="Plan X")
    plan2 = _seed_plan(db_session, product_id=p2.id, name="Plan Y")
    _seed_license(db_session, user, plan1, product_id=p1.id, license_key="AVS-AX-001")
    _seed_license(db_session, user, plan1, product_id=p1.id, license_key="AVS-AX-002")
    _seed_license(db_session, user, plan2, product_id=p2.id, license_key="AVS-AY-001")
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/products/analytics")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["licenses_by_product"]) == 2
    top = data["top_product"]
    assert top["label"] == "Product X"
    assert top["count"] == 2


# ── License Generation with Product ─────────────────────────


def test_generate_license_with_product(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    plan = _seed_plan(db_session, product_id=p.id, name="Gen Plan")
    db_session.commit()
    _login(api_client)
    resp = api_client.post(
        "/admin/api/licenses",
        data={
            "email": "gen@example.com",
            "first_name": "Gen",
            "last_name": "User",
            "plan_id": plan.id,
            "product_id": p.id,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["product_id"] == p.id
    assert data["license_key"].startswith("AVS-")


def test_generate_license_without_product(db_session: Session, api_client: TestClient):
    plan = _seed_plan(db_session, name="No Product Plan")
    db_session.commit()
    _login(api_client)
    resp = api_client.post(
        "/admin/api/licenses",
        data={
            "email": "noproduct@example.com",
            "first_name": "NP",
            "last_name": "User",
            "plan_id": plan.id,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["product_id"] is None


# ── Plan Assignment with Product ─────────────────────────────


def test_create_plan_with_product(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    db_session.commit()
    _login(api_client)
    resp = api_client.post(
        "/admin/api/plans",
        data={
            "name": "Product Plan",
            "duration_days": 365,
            "max_devices": 3,
            "is_active": "true",
            "product_id": p.id,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["product_id"] == p.id


def test_list_plans_includes_product(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, name="Plan Product", internal_code="AVS_PP")
    _seed_plan(db_session, product_id=p.id, name="Associated Plan")
    _seed_plan(db_session, name="Standalone Plan")
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/plans")
    assert resp.status_code == 200
    data = resp.json()
    associated = [pl for pl in data if pl["product_id"] is not None]
    standalone = [pl for pl in data if pl["product_id"] is None]
    assert len(associated) == 1
    assert len(standalone) == 1
    assert associated[0]["product_name"] == "Plan Product"


# ── Activation with Product Code ────────────────────────────


def test_activate_with_correct_product_code(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_PCOPT")
    user = User(email="act@example.com", first_name="A", last_name="U")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id, name="Act Plan")
    lic = License(
        license_key="AVS-ACT-0001",
        user_id=user.id,
        plan_id=plan.id,
        product_id=p.id,
        status="inactive",
    )
    db_session.add(lic)
    db_session.commit()

    resp = api_client.post(
        "/api/licenses/activate",
        json={
            "email": "act@example.com",
            "license_key": "AVS-ACT-0001",
            "device_fingerprint": "fp-act-001",
            "device_name": "Test PC",
            "app_version": "1.0.0",
            "product_code": "AVS_PCOPT",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["activation_success"] is True


def test_activate_with_wrong_product_code(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_PCOPT")
    user = User(email="wrong@example.com", first_name="W", last_name="U")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id, name="Wrong Plan")
    lic = License(
        license_key="AVS-WRONG-0001",
        user_id=user.id,
        plan_id=plan.id,
        product_id=p.id,
        status="inactive",
    )
    db_session.add(lic)
    db_session.commit()

    resp = api_client.post(
        "/api/licenses/activate",
        json={
            "email": "wrong@example.com",
            "license_key": "AVS-WRONG-0001",
            "device_fingerprint": "fp-wrong-001",
            "product_code": "AVS_WRONG_CODE",
        },
    )
    assert resp.status_code == 403
    data = resp.json()
    assert "PRODUCT_MISMATCH" in str(data["detail"])


def test_activate_without_product_code_backward_compat(db_session: Session, api_client: TestClient):
    """Activation without product_code should still work (backward compatible)."""
    p = _seed_product(db_session, internal_code="AVS_PCOPT")
    user = User(email="compat@example.com", first_name="C", last_name="U")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id, name="Compat Plan")
    lic = License(
        license_key="AVS-COMPAT-0001",
        user_id=user.id,
        plan_id=plan.id,
        product_id=p.id,
        status="inactive",
    )
    db_session.add(lic)
    db_session.commit()

    resp = api_client.post(
        "/api/licenses/activate",
        json={
            "email": "compat@example.com",
            "license_key": "AVS-COMPAT-0001",
            "device_fingerprint": "fp-compat-001",
            "app_version": "1.0.0",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["activation_success"] is True


def test_activate_retired_product_blocked(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_RETIRED", status="retired")
    user = User(email="retired@example.com", first_name="R", last_name="U")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id, name="Retired Plan")
    lic = License(
        license_key="AVS-RET-0001",
        user_id=user.id,
        plan_id=plan.id,
        product_id=p.id,
        status="inactive",
    )
    db_session.add(lic)
    db_session.commit()

    resp = api_client.post(
        "/api/licenses/activate",
        json={
            "email": "retired@example.com",
            "license_key": "AVS-RET-0001",
            "device_fingerprint": "fp-ret-001",
            "product_code": "AVS_RETIRED",
        },
    )
    assert resp.status_code == 403
    assert "PRODUCT_RETIRED" in str(resp.json()["detail"])


# ── Version Enforcement ─────────────────────────────────────


def test_activate_version_below_minimum_blocked(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_VER_MIN", minimum_version="1.5.0")
    user = User(email="vermin@example.com", first_name="V", last_name="M")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id, name="VerMin Plan")
    lic = License(
        license_key="AVS-VMIN-0001",
        user_id=user.id,
        plan_id=plan.id,
        product_id=p.id,
        status="inactive",
    )
    db_session.add(lic)
    db_session.commit()

    resp = api_client.post(
        "/api/licenses/activate",
        json={
            "email": "vermin@example.com",
            "license_key": "AVS-VMIN-0001",
            "device_fingerprint": "fp-vmin-001",
            "app_version": "1.0.0",
            "product_code": "AVS_VER_MIN",
        },
    )
    assert resp.status_code == 426
    assert "FORCE_UPGRADE_REQUIRED" in str(resp.json()["detail"])


def test_activate_version_below_force_upgrade_blocked(db_session: Session, api_client: TestClient):
    p = _seed_product(
        db_session,
        internal_code="AVS_VER_FU",
        minimum_version="0.5.0",
        force_upgrade_version="2.0.0",
    )
    user = User(email="verfu@example.com", first_name="V", last_name="F")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id, name="VerFU Plan")
    lic = License(
        license_key="AVS-VFU-0001",
        user_id=user.id,
        plan_id=plan.id,
        product_id=p.id,
        status="inactive",
    )
    db_session.add(lic)
    db_session.commit()

    resp = api_client.post(
        "/api/licenses/activate",
        json={
            "email": "verfu@example.com",
            "license_key": "AVS-VFU-0001",
            "device_fingerprint": "fp-vfu-001",
            "app_version": "1.0.0",
            "product_code": "AVS_VER_FU",
        },
    )
    assert resp.status_code == 426


def test_activate_version_outdated_warning(db_session: Session, api_client: TestClient):
    """Version below latest but above minimum should get a warning but succeed."""
    p = _seed_product(
        db_session,
        internal_code="AVS_VER_WARN",
        minimum_version="0.9.0",
        latest_version="2.0.0",
        force_upgrade_version=None,
    )
    user = User(email="verwarn@example.com", first_name="V", last_name="W")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id, name="VerWarn Plan")
    lic = License(
        license_key="AVS-VW-0001",
        user_id=user.id,
        plan_id=plan.id,
        product_id=p.id,
        status="inactive",
    )
    db_session.add(lic)
    db_session.commit()

    resp = api_client.post(
        "/api/licenses/activate",
        json={
            "email": "verwarn@example.com",
            "license_key": "AVS-VW-0001",
            "device_fingerprint": "fp-vw-001",
            "app_version": "1.0.0",
            "product_code": "AVS_VER_WARN",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["activation_success"] is True
    assert data["version_warning"] is not None
    assert "2.0.0" in data["version_warning"]
    assert data["force_upgrade"] is False


# ── Validation with Product Code ────────────────────────────


def test_validate_with_correct_product_code(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_VAL")
    user = User(email="val@example.com", first_name="V", last_name="U")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id, name="Val Plan")
    lic = _seed_license(db_session, user, plan, product_id=p.id, license_key="AVS-VAL-0001")
    _seed_device(db_session, lic, device_fingerprint="fp-val-001")
    db_session.commit()

    resp = api_client.post(
        "/api/licenses/validate",
        json={
            "license_key": "AVS-VAL-0001",
            "device_fingerprint": "fp-val-001",
            "product_code": "AVS_VAL",
            "app_version": "1.0.0",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["valid"] is True


def test_validate_with_wrong_product_code(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_VAL2")
    user = User(email="val2@example.com", first_name="V", last_name="U2")
    db_session.add(user)
    db_session.flush()
    plan = _seed_plan(db_session, product_id=p.id, name="Val2 Plan")
    lic = _seed_license(db_session, user, plan, product_id=p.id, license_key="AVS-VAL2-0001")
    _seed_device(db_session, lic, device_fingerprint="fp-val2-001")
    db_session.commit()

    resp = api_client.post(
        "/api/licenses/validate",
        json={
            "license_key": "AVS-VAL2-0001",
            "device_fingerprint": "fp-val2-001",
            "product_code": "WRONG_CODE",
        },
    )
    assert resp.status_code == 403
    assert "PRODUCT_MISMATCH" in str(resp.json()["detail"])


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
