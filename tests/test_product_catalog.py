"""Tests for the Product Catalog — customer-facing endpoints and seed validation.

Covers:
- Public product listing (active only)
- Public product retrieval by code
- Inactive products hidden from public API
- Product creation via admin API with new fields
- Duplicate product code rejection
- Seed validation (optimizer product exists after migration)
- Product download model
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.product import Product, ProductDownload


# ── Helpers ─────────────────────────────────────────────────


def _login(client: TestClient) -> None:
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=False,
    )


def _seed_active_product(session: Session, **kwargs) -> Product:
    from sqlalchemy import select as sa_select

    code = kwargs.get("internal_code", "optimizer")
    existing = session.execute(
        sa_select(Product).where(Product.internal_code == code)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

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


# ── Public Product API ──────────────────────────────────────


class TestPublicProductList:
    """GET /api/products — customer-safe listing."""

    def test_list_empty(self, api_client: TestClient, db_session: Session):
        # Clean up any seeded data for this test
        from sqlalchemy import delete as sa_delete

        db_session.execute(sa_delete(ProductDownload))
        db_session.execute(sa_delete(Product))
        db_session.commit()

        r = api_client.get("/api/products")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 0
        assert data["items"] == []

    def test_list_active_products(self, api_client: TestClient, db_session: Session):
        _seed_active_product(db_session, internal_code="optimizer")
        _seed_active_product(db_session, name="AVS VPN", internal_code="vpn", short_name="VPN")
        db_session.commit()

        r = api_client.get("/api/products")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 2
        codes = [item["code"] for item in data["items"]]
        assert "optimizer" in codes
        assert "vpn" in codes

    def test_list_excludes_inactive(self, api_client: TestClient, db_session: Session):
        _seed_active_product(db_session, internal_code="optimizer")
        _seed_active_product(db_session, name="Old Product", internal_code="old", status="retired")
        db_session.commit()

        r = api_client.get("/api/products")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["items"][0]["code"] == "optimizer"

    def test_list_excludes_beta(self, api_client: TestClient, db_session: Session):
        _seed_active_product(db_session, internal_code="optimizer")
        _seed_active_product(db_session, name="Beta Product", internal_code="beta_prod", status="beta")
        db_session.commit()

        r = api_client.get("/api/products")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["items"][0]["code"] == "optimizer"

    def test_list_sorted_by_sort_order(self, api_client: TestClient, db_session: Session):
        _seed_active_product(db_session, name="Z Product", internal_code="z_code", sort_order=10)
        _seed_active_product(db_session, name="A Product", internal_code="a_code", sort_order=1)
        db_session.commit()

        r = api_client.get("/api/products")
        assert r.status_code == 200
        data = r.json()
        assert data["items"][0]["code"] == "a_code"
        assert data["items"][1]["code"] == "z_code"

    def test_list_no_admin_fields(self, api_client: TestClient, db_session: Session):
        _seed_active_product(db_session, internal_code="optimizer")
        db_session.commit()

        r = api_client.get("/api/products")
        assert r.status_code == 200
        item = r.json()["items"][0]
        assert "id" not in item
        assert "internal_code" not in item
        assert "minimum_version" not in item
        assert "force_upgrade_version" not in item
        assert "website" not in item
        assert "support_email" not in item
        assert "status" not in item


class TestPublicProductByCode:
    """GET /api/products/{code} — single product retrieval."""

    def test_get_by_code_success(self, api_client: TestClient, db_session: Session):
        _seed_active_product(db_session, internal_code="optimizer")
        db_session.commit()

        r = api_client.get("/api/products/optimizer")
        assert r.status_code == 200
        data = r.json()
        assert data["code"] == "optimizer"
        assert data["name"] == "AVS AI Shield : Security & PC Intelligence"
        assert data["is_free"] is True
        assert data["supports_subscription"] is True
        assert data["category"] == "Security & PC Intelligence"
        assert data["platform"] == "Windows"
        assert data["current_version"] == "1.0.0"

    def test_get_by_code_not_found(self, api_client: TestClient):
        r = api_client.get("/api/products/nonexistent")
        assert r.status_code == 404

    def test_get_by_code_inactive_not_found(self, api_client: TestClient, db_session: Session):
        _seed_active_product(db_session, internal_code="old", status="retired")
        db_session.commit()

        r = api_client.get("/api/products/old")
        assert r.status_code == 404

    def test_get_by_code_includes_downloads(self, api_client: TestClient, db_session: Session):
        p = _seed_active_product(db_session, internal_code="optimizer")
        dl = ProductDownload(
            product_id=p.id,
            platform="Windows",
            download_url="https://downloads.avsshield.com/optimizer/setup.exe",
            version="1.0.0",
            is_active=True,
        )
        db_session.add(dl)
        db_session.commit()

        r = api_client.get("/api/products/optimizer")
        assert r.status_code == 200
        data = r.json()
        assert len(data["downloads"]) == 1
        assert data["downloads"][0]["platform"] == "Windows"
        assert data["downloads"][0]["version"] == "1.0.0"

    def test_get_by_code_excludes_inactive_downloads(self, api_client: TestClient, db_session: Session):
        p = _seed_active_product(db_session, internal_code="optimizer")
        dl1 = ProductDownload(
            product_id=p.id,
            platform="Windows",
            download_url="https://downloads.avsshield.com/optimizer/setup.exe",
            version="1.0.0",
            is_active=True,
        )
        dl2 = ProductDownload(
            product_id=p.id,
            platform="macOS",
            download_url="https://downloads.avsshield.com/optimizer/mac.dmg",
            version="1.0.0",
            is_active=False,
        )
        db_session.add_all([dl1, dl2])
        db_session.commit()

        r = api_client.get("/api/products/optimizer")
        assert r.status_code == 200
        data = r.json()
        assert len(data["downloads"]) == 1
        assert data["downloads"][0]["platform"] == "Windows"


# ── Admin Product CRUD with New Fields ──────────────────────


class TestAdminProductCreate:
    """POST /admin/api/products — admin product creation with catalog fields."""

    def test_create_with_all_fields(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        r = api_client.post(
            "/admin/api/products",
            data={
                "name": "AVS VPN",
                "internal_code": "vpn",
                "short_name": "VPN",
                "display_name": "AVS Shield VPN",
                "description": "Secure VPN service",
                "category": "Security",
                "product_type": "software",
                "edition": "Pro",
                "current_version": "2.0.0",
                "platform": "Windows",
                "download_url": "https://downloads.avsshield.com/vpn/setup.exe",
                "status": "active",
                "sort_order": "2",
                "is_free": "false",
                "supports_trial": "true",
                "supports_subscription": "true",
            },
        )
        assert r.status_code == 201
        data = r.json()
        assert data["name"] == "AVS VPN"
        assert data["internal_code"] == "vpn"
        assert data["category"] == "Security"
        assert data["platform"] == "Windows"
        assert data["is_free"] is False
        assert data["supports_trial"] is True
        assert data["supports_subscription"] is True
        assert data["sort_order"] == 2
        assert data["uuid"] is not None

    def test_create_duplicate_code(self, api_client: TestClient, db_session: Session):
        _seed_active_product(db_session, internal_code="optimizer")
        db_session.commit()
        _login(api_client)
        r = api_client.post(
            "/admin/api/products",
            data={"name": "Duplicate", "internal_code": "optimizer", "status": "active"},
        )
        assert r.status_code == 400
        assert "already exists" in r.json()["detail"]

    def test_create_minimal_fields(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        r = api_client.post(
            "/admin/api/products",
            data={"name": "Minimal Product", "internal_code": "minimal", "status": "active"},
        )
        assert r.status_code == 201
        data = r.json()
        assert data["name"] == "Minimal Product"
        assert data["is_free"] is False
        assert data["supports_trial"] is False
        assert data["supports_subscription"] is False
        assert data["sort_order"] == 0


class TestAdminProductUpdate:
    """PUT /admin/api/products/{id} — admin product update with catalog fields."""

    def test_update_new_fields(self, api_client: TestClient, db_session: Session):
        p = _seed_active_product(db_session, internal_code="optimizer")
        db_session.commit()
        _login(api_client)
        r = api_client.put(
            f"/admin/api/products/{p.id}",
            data={"category": "Security", "is_free": "false", "supports_trial": "true"},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["category"] == "Security"
        assert data["is_free"] is False
        assert data["supports_trial"] is True


# ── Seed Validation ─────────────────────────────────────────


class TestSeedValidation:
    """Verify that the seed data is created correctly."""

    def test_optimizer_product_seeded(self, db_session: Session):
        """The seed_products function should create the optimizer product."""
        from app.customer.seed import seed_products

        seed_products(db_session)

        from sqlalchemy import select

        p = db_session.execute(
            select(Product).where(Product.internal_code == "optimizer")
        ).scalar_one_or_none()
        assert p is not None
        assert p.name == "AVS AI Shield : Security & PC Intelligence"
        assert p.category == "Utility"
        assert p.platform == "Windows"
        assert p.status == "active"
        assert p.is_free is True
        assert p.supports_subscription is True

    def test_optimizer_download_seeded(self, db_session: Session):
        """The seed_products function should create a Windows download for optimizer."""
        from app.customer.seed import seed_products

        seed_products(db_session)

        from sqlalchemy import select

        p = db_session.execute(
            select(Product).where(Product.internal_code == "optimizer")
        ).scalar_one_or_none()
        assert p is not None

        dl = db_session.execute(
            select(ProductDownload).where(
                ProductDownload.product_id == p.id,
                ProductDownload.platform == "Windows",
            )
        ).scalar_one_or_none()
        assert dl is not None
        assert dl.is_active is True
        assert dl.download_url is not None

    def test_seed_is_idempotent(self, db_session: Session):
        """Running seed_products twice should not create duplicates."""
        from app.customer.seed import seed_products

        seed_products(db_session)
        seed_products(db_session)

        from sqlalchemy import select, func

        count = db_session.execute(
            select(func.count()).select_from(Product).where(Product.internal_code == "optimizer")
        ).scalar_one()
        assert count == 1


# ── Product Download Model ──────────────────────────────────


class TestProductDownload:
    """Tests for the ProductDownload model."""

    def test_download_cascade_delete(self, db_session: Session):
        """Deleting a product should cascade-delete its downloads."""
        p = _seed_active_product(db_session, internal_code="temp")
        dl = ProductDownload(
            product_id=p.id,
            platform="Windows",
            download_url="https://example.com/setup.exe",
            is_active=True,
        )
        db_session.add(dl)
        db_session.commit()

        db_session.delete(p)
        db_session.commit()

        from sqlalchemy import select

        remaining = db_session.execute(
            select(ProductDownload).where(ProductDownload.product_id == p.id)
        ).scalar_one_or_none()
        assert remaining is None

    def test_multiple_platforms(self, api_client: TestClient, db_session: Session):
        """A product can have downloads for multiple platforms."""
        p = _seed_active_product(db_session, internal_code="optimizer")
        for plat in ["Windows", "macOS", "Linux"]:
            dl = ProductDownload(
                product_id=p.id,
                platform=plat,
                download_url=f"https://downloads.avsshield.com/optimizer/{plat.lower()}.pkg",
                version="1.0.0",
                is_active=True,
            )
            db_session.add(dl)
        db_session.commit()

        r = api_client.get("/api/products/optimizer")
        assert r.status_code == 200
        data = r.json()
        platforms = [d["platform"] for d in data["downloads"]]
        assert "Windows" in platforms
        assert "macOS" in platforms
        assert "Linux" in platforms


# ── No Auth Required for Public Endpoints ───────────────────


class TestPublicProductNoAuth:
    """Public product endpoints should not require authentication."""

    def test_list_no_auth_needed(self, api_client: TestClient):
        r = api_client.get("/api/products")
        assert r.status_code == 200

    def test_get_by_code_no_auth_needed(self, api_client: TestClient, db_session: Session):
        _seed_active_product(db_session, internal_code="optimizer")
        db_session.commit()

        r = api_client.get("/api/products/optimizer")
        assert r.status_code == 200
