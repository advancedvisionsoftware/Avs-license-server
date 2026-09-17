"""Tests for the Customer Dashboard API.

Covers:
- Authenticated dashboard access
- Unauthorized access (no token)
- Dashboard with seeded products
- Dashboard with no products
- Response schema validation
- Admin access denied (non-customer token)
- Products show owned=true, edition=FREE for FREE customers
- Downloads included for active products
- Account preferences returned
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.product import Product, ProductDownload


# ── Helpers ───────────────────────────────────────────────────

VALID_PASSWORD = "SecurePass123"
VALID_EMAIL = "dash@example.com"
VALID_PHONE = "+1234567890"


def _register(client: TestClient, email: str = VALID_EMAIL, phone: str = VALID_PHONE):
    return client.post(
        "/api/customer/auth/register",
        json={
            "first_name": "Vijay",
            "last_name": "Mehra",
            "email": email,
            "phone_number": phone,
            "password": VALID_PASSWORD,
            "confirm_password": VALID_PASSWORD,
        },
    )


def _login(client: TestClient, email: str = VALID_EMAIL):
    return client.post(
        "/api/customer/auth/login",
        json={"identifier": email, "password": VALID_PASSWORD},
    )


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_product(session: Session, **kwargs) -> Product:
    defaults = dict(
        name="AVS Shield Optimizer",
        internal_code="optimizer",
        short_name="Optimizer",
        display_name="AVS Shield Optimizer",
        description="All-in-one PC optimization suite.",
        category="Utility",
        product_type="software",
        edition="Standard",
        current_version="1.0.0",
        platform="Windows",
        download_url="https://downloads.avsshield.com/optimizer/setup.exe",
        icon="/icons/optimizer.png",
        status="active",
        sort_order=1,
        is_free=True,
        supports_subscription=True,
    )
    defaults.update(kwargs)
    p = Product(**defaults)
    session.add(p)
    session.flush()
    return p


# ── Tests ─────────────────────────────────────────────────────


class TestDashboardAuth:
    """Authentication and authorization tests."""

    def test_unauthorized_no_token(self, api_client: TestClient):
        r = api_client.get("/api/customer/dashboard")
        assert r.status_code == 401

    def test_unauthorized_invalid_token(self, api_client: TestClient):
        r = api_client.get(
            "/api/customer/dashboard",
            headers=_auth_header("invalid.token.here"),
        )
        assert r.status_code == 401

    def test_authenticated_success(self, api_client: TestClient):
        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200

    def test_admin_access_denied(self, api_client: TestClient):
        """Admin session-based auth should not work on customer endpoints."""
        api_client.post(
            "/admin/login",
            data={"username": "admin", "password": "admin123"},
            follow_redirects=False,
        )
        r = api_client.get("/api/customer/dashboard")
        assert r.status_code == 401


class TestDashboardResponse:
    """Response shape and content tests."""

    def test_response_schema(self, api_client: TestClient):
        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()

        assert "customer" in data
        assert "products" in data
        assert "licenses" in data
        assert "devices" in data
        assert "downloads" in data
        assert "account" in data

        customer = data["customer"]
        assert customer["first_name"] == "Vijay"
        assert customer["last_name"] == "Mehra"
        assert customer["email"] == VALID_EMAIL
        assert customer["phone_number"] == VALID_PHONE
        assert "id" in customer
        assert "account_status" in customer
        assert "email_verified" in customer
        assert "phone_verified" in customer
        assert "created_at" in customer
        assert "last_login" in customer
        assert customer["plan"] == "FREE"
        assert customer["plan_status"] == "ACTIVE"

    def test_customer_display_name(self, api_client: TestClient):
        """Customer summary should include display_name."""
        api_client.post(
            "/api/customer/auth/register",
            json={
                "first_name": "Vijay",
                "last_name": "Mehra",
                "display_name": "Vijay M",
                "email": "display@example.com",
                "phone_number": "+1987654321",
                "password": VALID_PASSWORD,
                "confirm_password": VALID_PASSWORD,
            },
        )
        login = _login(api_client, email="display@example.com")
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        assert r.json()["customer"]["display_name"] == "Vijay M"

    def test_licenses_empty(self, api_client: TestClient):
        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        assert r.json()["licenses"] == []

    def test_devices_empty(self, api_client: TestClient):
        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        assert r.json()["devices"] == []

    def test_account_preferences(self, api_client: TestClient):
        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        account = r.json()["account"]
        assert "theme" in account
        assert "language" in account
        assert "timezone" in account
        assert "notification_preferences" in account


class TestDashboardProducts:
    """Product catalog in dashboard."""

    def test_products_with_seeded_data(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, internal_code="optimizer")
        db_session.commit()

        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert len(data["products"]) == 1
        product = data["products"][0]
        assert product["code"] == "optimizer"
        assert product["name"] == "AVS AI Shield : Security & PC Intelligence"
        assert product["category"] == "Utility"
        assert product["platform"] == "Windows"
        assert product["current_version"] == "1.0.0"
        assert product["owned"] is True
        assert product["edition"] == "FREE"
        assert product["trial_available"] is False
        assert product["subscription_available"] is True

    def test_products_empty(self, api_client: TestClient, db_session: Session):
        from sqlalchemy import delete as sa_delete

        db_session.execute(sa_delete(ProductDownload))
        db_session.execute(sa_delete(Product))
        db_session.commit()

        _register(api_client, email="empty@example.com", phone="+1111111111")
        login = _login(api_client, email="empty@example.com")
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        assert r.json()["products"] == []

    def test_products_excludes_inactive(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, internal_code="optimizer", status="active")
        _seed_product(db_session, name="Old Product", internal_code="old", status="retired")
        db_session.commit()

        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        products = r.json()["products"]
        assert len(products) == 1
        assert products[0]["code"] == "optimizer"

    def test_products_sorted_by_sort_order(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, name="Z Product", internal_code="z_code", sort_order=10)
        _seed_product(db_session, name="A Product", internal_code="a_code", sort_order=1)
        db_session.commit()

        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        products = r.json()["products"]
        assert products[0]["code"] == "a_code"
        assert products[1]["code"] == "z_code"

    def test_free_customer_owns_products(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, internal_code="optimizer")
        db_session.commit()

        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        for product in r.json()["products"]:
            assert product["owned"] is True
            assert product["edition"] == "FREE"


class TestDashboardDownloads:
    """Downloads in dashboard."""

    def test_downloads_with_active_product(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session, internal_code="optimizer")
        dl = ProductDownload(
            product_id=p.id,
            platform="Windows",
            download_url="https://downloads.avsshield.com/optimizer/setup.exe",
            version="1.0.0",
            is_active=True,
        )
        db_session.add(dl)
        db_session.commit()

        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        downloads = r.json()["downloads"]
        assert len(downloads) == 1
        assert downloads[0]["product"] == "optimizer"
        assert downloads[0]["platform"] == "Windows"
        assert downloads[0]["download_url"] is not None
        assert downloads[0]["version"] == "1.0.0"

    def test_downloads_excludes_inactive(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session, internal_code="optimizer")
        dl1 = ProductDownload(
            product_id=p.id,
            platform="Windows",
            download_url="https://example.com/win.exe",
            version="1.0.0",
            is_active=True,
        )
        dl2 = ProductDownload(
            product_id=p.id,
            platform="macOS",
            download_url="https://example.com/mac.dmg",
            version="1.0.0",
            is_active=False,
        )
        db_session.add_all([dl1, dl2])
        db_session.commit()

        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        downloads = r.json()["downloads"]
        assert len(downloads) == 1
        assert downloads[0]["platform"] == "Windows"

    def test_downloads_empty_when_no_products(self, api_client: TestClient, db_session: Session):
        from sqlalchemy import delete as sa_delete

        db_session.execute(sa_delete(ProductDownload))
        db_session.execute(sa_delete(Product))
        db_session.commit()

        _register(api_client, email="nodl@example.com", phone="+1222222222")
        login = _login(api_client, email="nodl@example.com")
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        assert r.json()["downloads"] == []

    def test_downloads_multiple_platforms(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session, internal_code="optimizer")
        for plat in ["Windows", "macOS", "Linux"]:
            dl = ProductDownload(
                product_id=p.id,
                platform=plat,
                download_url=f"https://example.com/{plat.lower()}.pkg",
                version="1.0.0",
                is_active=True,
            )
            db_session.add(dl)
        db_session.commit()

        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        downloads = r.json()["downloads"]
        platforms = [d["platform"] for d in downloads]
        assert "Windows" in platforms
        assert "macOS" in platforms
        assert "Linux" in platforms
