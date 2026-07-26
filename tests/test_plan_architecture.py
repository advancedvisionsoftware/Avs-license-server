"""Tests for the new plan-based architecture.

Covers:
- Registration creates FREE plan (no entitlement, no license)
- Dashboard shows plan=FREE for new customers
- Desktop auth returns plan + features
- No license for FREE customers
- Plan endpoint returns correct plan
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.customer_account import CustomerAccount
from app.models.customer_plan import CustomerPlan, PlanStatus, PlanType
from app.models.customer_entitlement import (
    CustomerEntitlement,
    EntitlementStatus,
)
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.product import Product, ProductDownload

VALID_EMAIL = "test@example.com"
VALID_PHONE = "+1234567890"
VALID_PASSWORD = "TestPass123!"


def _register(
    client: TestClient,
    *,
    email: str = VALID_EMAIL,
    phone: str = VALID_PHONE,
    password: str = VALID_PASSWORD,
    first_name: str = "Test",
    last_name: str = "User",
) -> dict:
    r = client.post(
        "/api/customer/auth/register",
        json={
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "phone_number": phone,
            "password": password,
            "confirm_password": password,
        },
    )
    assert r.status_code == 201, f"Registration failed: {r.status_code} {r.text}"
    return r.json()


def _login(
    client: TestClient,
    *,
    email: str = VALID_EMAIL,
    password: str = VALID_PASSWORD,
) -> dict:
    r = client.post(
        "/api/customer/auth/login",
        json={"identifier": email, "password": password},
    )
    assert r.status_code == 200, f"Login failed: {r.status_code} {r.text}"
    return r.json()


def _auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _seed_product(db_session: Session) -> Product:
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
        download_url="https://downloads.avsshield.com/optimizer/AVS-Shield-Optimizer-Setup.exe",
        website="https://avsshield.com/optimizer",
        support_email="support@avsshield.com",
        icon="/icons/optimizer.png",
        status="active",
        sort_order=1,
        is_free=True,
        supports_trial=False,
        supports_subscription=True,
    )
    db_session.add(p)
    db_session.flush()
    dl = ProductDownload(
        product_id=p.id,
        platform="Windows",
        download_url="https://downloads.avsshield.com/optimizer/AVS-Shield-Optimizer-Setup.exe",
        version="1.0.0",
        is_active=True,
    )
    db_session.add(dl)
    return p


class TestRegistrationCreatesFreePlan:
    """Registration should create a FREE plan but no entitlement or license."""

    def test_registration_creates_free_plan(self, api_client: TestClient, db_session: Session):
        _register(api_client, email="plan1@example.com", phone="+1111111111")

        acct = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == "plan1@example.com")
        ).scalar_one()

        plan = db_session.execute(
            select(CustomerPlan).where(
                CustomerPlan.customer_id == acct.id,
                CustomerPlan.status == PlanStatus.ACTIVE.value,
            )
        ).scalar_one()

        assert plan.plan == PlanType.FREE.value
        assert plan.status == PlanStatus.ACTIVE.value

    def test_registration_no_entitlement(self, api_client: TestClient, db_session: Session):
        _register(api_client, email="plan2@example.com", phone="+1222222222")

        acct = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == "plan2@example.com")
        ).scalar_one()

        entitlements = db_session.execute(
            select(CustomerEntitlement).where(CustomerEntitlement.customer_id == acct.id)
        ).scalars().all()
        assert len(entitlements) == 0

    def test_registration_no_license(self, api_client: TestClient, db_session: Session):
        _register(api_client, email="plan3@example.com", phone="+1333333333")

        acct = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == "plan3@example.com")
        ).scalar_one()

        licenses = db_session.execute(
            select(EntitlementLicense).where(EntitlementLicense.customer_id == acct.id)
        ).scalars().all()
        assert len(licenses) == 0


class TestDashboardShowsPlan:
    """Dashboard should show the customer's plan."""

    def test_dashboard_shows_free_plan(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="dash1@example.com", phone="+1444444444")
        login = _login(api_client, email="dash1@example.com")
        token = login["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["customer"]["plan"] == "FREE"
        assert data["customer"]["plan_status"] == "ACTIVE"

    def test_dashboard_licenses_empty_for_free(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="dash2@example.com", phone="+1555555555")
        login = _login(api_client, email="dash2@example.com")
        token = login["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["licenses"] == []

    def test_dashboard_downloads_available_for_free(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="dash3@example.com", phone="+1666666666")
        login = _login(api_client, email="dash3@example.com")
        token = login["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert len(data["downloads"]) > 0
        assert data["downloads"][0]["download_url"] is not None


class TestDesktopAuth:
    """Desktop authentication endpoint."""

    def test_desktop_auth_free(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="desk1@example.com", phone="+1777777777")
        _login(api_client, email="desk1@example.com")

        r = api_client.post(
            "/api/customer/desktop/auth",
            json={"identifier": "desk1@example.com", "password": VALID_PASSWORD},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["plan"] == "FREE"
        assert data["license"] is None
        assert "pc_scan" in data["features"]
        assert "deep_clean" not in data["features"]

    def test_desktop_auth_invalid_credentials(self, api_client: TestClient):
        r = api_client.post(
            "/api/customer/desktop/auth",
            json={"identifier": "nonexistent@example.com", "password": "wrong"},
        )
        assert r.status_code == 401

    def test_desktop_auth_no_token_required(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="desk2@example.com", phone="+1888888888")

        r = api_client.post(
            "/api/customer/desktop/auth",
            json={"identifier": "desk2@example.com", "password": VALID_PASSWORD},
        )
        assert r.status_code == 200


class TestPlanEndpoint:
    """GET /api/customer/plan endpoint."""

    def test_plan_endpoint_returns_free(self, api_client: TestClient):
        _register(api_client, email="planep1@example.com", phone="+1999999999")
        login = _login(api_client, email="planep1@example.com")
        token = login["access_token"]

        r = api_client.get("/api/customer/plan", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["plan"] == "FREE"
        assert data["status"] == "ACTIVE"

    def test_plan_endpoint_requires_auth(self, api_client: TestClient):
        r = api_client.get("/api/customer/plan")
        assert r.status_code == 401
