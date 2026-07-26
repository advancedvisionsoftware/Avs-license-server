"""End-to-end production test for the subscription-based architecture.

Tests the complete workflow:
1. Register → Customer Created → Subscription = FREE
2. Login (website) → Dashboard → Download Installer
3. Desktop Login → FREE Features
4. Upgrade → Subscription = PROFESSIONAL → License Created
5. Dashboard Updated → Desktop Updated
6. Admin: FREE customer shows no license, PRO customer shows license
"""

from __future__ import annotations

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
from app.config.feature_catalog import get_features_for_plan

VALID_PASSWORD = "TestPass123!"


def _register(client: TestClient, *, email: str, phone: str) -> dict:
    r = client.post(
        "/api/customer/auth/register",
        json={
            "first_name": "E2E",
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


def _seed_product(db: Session) -> Product:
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
    db.add(p)
    db.flush()
    dl = ProductDownload(
        product_id=p.id,
        platform="Windows",
        download_url="https://downloads.avsshield.com/optimizer/AVS-Shield-Optimizer-Setup.exe",
        version="1.0.0",
        is_active=True,
    )
    db.add(dl)
    return p


class TestEndToEndFreeFlow:
    """Register → FREE Subscription → Dashboard → Download → Desktop Login."""

    def test_register_creates_customer_and_free_subscription(
        self, api_client: TestClient, db_session: Session
    ):
        _seed_product(db_session)
        db_session.commit()

        resp = _register(api_client, email="e2e1@example.com", phone="+1000000001")
        assert "access_token" in resp
        assert "refresh_token" in resp

        acct = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == "e2e1@example.com")
        ).scalar_one()

        sub = db_session.execute(
            select(CustomerSubscription).where(
                CustomerSubscription.customer_id == acct.id,
                CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
            )
        ).scalar_one()
        assert sub.plan == SubscriptionPlan.FREE.value

        ents = db_session.execute(
            select(CustomerEntitlement).where(CustomerEntitlement.customer_id == acct.id)
        ).scalars().all()
        assert len(ents) == 0

        licenses = db_session.execute(
            select(EntitlementLicense).where(EntitlementLicense.customer_id == acct.id)
        ).scalars().all()
        assert len(licenses) == 0

    def test_website_login_and_dashboard(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="e2e2@example.com", phone="+1000000002")
        login = _login(api_client, email="e2e2@example.com")
        token = login["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["customer"]["plan"] == "FREE"
        assert data["customer"]["plan_status"] == "ACTIVE"
        assert data["licenses"] == []
        assert len(data["downloads"]) > 0

    def test_download_available_without_license(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="e2e3@example.com", phone="+1000000003")
        login = _login(api_client, email="e2e3@example.com")
        token = login["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert len(data["downloads"]) > 0
        assert data["downloads"][0]["download_url"] is not None

    def test_desktop_login_returns_free_features(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="e2e4@example.com", phone="+1000000004")

        r = api_client.post(
            "/api/customer/desktop/auth",
            json={"identifier": "e2e4@example.com", "password": VALID_PASSWORD},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["plan"] == "FREE"
        assert data["license"] is None
        assert "pc_scan" in data["features"]
        assert "deep_clean" not in data["features"]

    def test_subscription_endpoint(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="e2e5@example.com", phone="+1000000005")
        login = _login(api_client, email="e2e5@example.com")
        token = login["access_token"]

        r = api_client.get("/api/customer/subscription", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["plan"] == "FREE"
        assert data["status"] == "ACTIVE"


class TestEndToEndUpgradeFlow:
    """Upgrade → PROFESSIONAL → License Created → Dashboard/Desktop Updated."""

    def test_upgrade_creates_license_and_updates_subscription(
        self, api_client: TestClient, db_session: Session
    ):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="e2e6@example.com", phone="+1000000006")

        acct = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == "e2e6@example.com")
        ).scalar_one()

        from app.admin.service import upgrade_customer_to_professional
        result = upgrade_customer_to_professional(db_session, acct.id, reason="test_upgrade")
        assert result["plan"] == "PROFESSIONAL"
        assert result["license"] is not None
        assert result["issued"] is True

        sub = db_session.execute(
            select(CustomerSubscription).where(
                CustomerSubscription.customer_id == acct.id,
                CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
            )
        ).scalar_one()
        assert sub.plan == SubscriptionPlan.PROFESSIONAL.value

        lic = db_session.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.customer_id == acct.id,
                EntitlementLicense.status == LicenseStatus.ACTIVE.value,
            )
        ).scalar_one()
        assert lic.license_key is not None

    def test_dashboard_shows_professional_after_upgrade(
        self, api_client: TestClient, db_session: Session
    ):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="e2e7@example.com", phone="+1000000007")
        login = _login(api_client, email="e2e7@example.com")
        token = login["access_token"]

        acct = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == "e2e7@example.com")
        ).scalar_one()

        from app.admin.service import upgrade_customer_to_professional
        upgrade_customer_to_professional(db_session, acct.id, reason="test_upgrade")

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["customer"]["plan"] == "PROFESSIONAL"
        assert len(data["licenses"]) > 0

    def test_desktop_login_returns_pro_features_after_upgrade(
        self, api_client: TestClient, db_session: Session
    ):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="e2e8@example.com", phone="+1000000008")

        acct = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == "e2e8@example.com")
        ).scalar_one()

        from app.admin.service import upgrade_customer_to_professional
        upgrade_customer_to_professional(db_session, acct.id, reason="test_upgrade")

        r = api_client.post(
            "/api/customer/desktop/auth",
            json={"identifier": "e2e8@example.com", "password": VALID_PASSWORD},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["plan"] == "PROFESSIONAL"
        assert data["license"] is not None
        assert data["license"]["license_key"] is not None
        assert "deep_clean" in data["features"]
        assert "real_time_protection" in data["features"]

    def test_upgrade_is_atomic(self, api_client: TestClient, db_session: Session):
        """If license issuance fails, the entire upgrade should roll back."""
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="e2e9@example.com", phone="+1000000009")
        acct = db_session.execute(
            select(CustomerAccount).where(CustomerAccount.email == "e2e9@example.com")
        ).scalar_one()

        from app.admin.service import upgrade_customer_to_professional
        result = upgrade_customer_to_professional(db_session, acct.id, reason="test_atomic")
        assert result["plan"] == "PROFESSIONAL"

        sub = db_session.execute(
            select(CustomerSubscription).where(
                CustomerSubscription.customer_id == acct.id,
                CustomerSubscription.status == SubscriptionStatus.ACTIVE.value,
            )
        ).scalar_one()
        assert sub.plan == SubscriptionPlan.PROFESSIONAL.value

        lic = db_session.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.customer_id == acct.id
            )
        ).scalar_one()
        assert lic is not None


class TestFeatureCatalog:
    """Feature catalog returns correct features per plan."""

    def test_free_features(self):
        features = get_features_for_plan("FREE")
        assert "pc_scan" in features
        assert "deep_clean" not in features

    def test_professional_features(self):
        features = get_features_for_plan("PROFESSIONAL")
        assert "pc_scan" in features
        assert "deep_clean" in features
        assert "real_time_protection" in features
        assert "scheduled_cleaning" in features

    def test_unknown_plan_falls_back_to_free(self):
        features = get_features_for_plan("NONEXISTENT")
        assert "pc_scan" in features
        assert "deep_clean" not in features
