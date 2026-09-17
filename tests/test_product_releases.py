"""Tests for Product Manifest & Release Service (Milestone 3.2).

Covers:
- Migration (table exists with correct columns)
- Create release
- Update release
- Delete release
- Publish release
- Latest release lookup
- Manifest endpoint
- Unpublished release hidden
- Multiple versions
- Multiple platforms
- Multiple channels
- Semantic version ordering
- Admin authentication
- Customer endpoint
- No published release (404)
- Seed validation
- Filtering
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.models.product import Product
from app.models.product_release import Platform, ProductRelease, ReleaseChannel


# ── Helpers ───────────────────────────────────────────────────


def _seed_product(session: Session, **kwargs) -> Product:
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


def _login(client: TestClient) -> None:
    """Log in as admin via the login form."""
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=False,
    )


def _create_release(
    session: Session,
    product_id: int,
    version: str = "1.0.0",
    channel: str = ReleaseChannel.STABLE.value,
    platform: str = Platform.WINDOWS_X64.value,
    published: bool = True,
    **kwargs,
) -> ProductRelease:
    release = ProductRelease(
        uuid=kwargs.get("uuid", f"uuid-{version}-{channel}-{platform}-{product_id}"),
        product_id=product_id,
        version=version,
        release_channel=channel,
        platform=platform,
        release_notes=kwargs.get("release_notes", "Test release"),
        download_url=kwargs.get("download_url", "https://example.com/download.exe"),
        sha256_checksum=kwargs.get("sha256_checksum", "a" * 64),
        file_size=kwargs.get("file_size", 50000000),
        minimum_supported_version=kwargs.get("minimum_supported_version"),
        force_update=kwargs.get("force_update", False),
        published=published,
        published_at=kwargs.get("published_at", datetime.now(timezone.utc) if published else None),
    )
    session.add(release)
    session.flush()
    return release


# ── Migration Tests ───────────────────────────────────────────


class TestMigration:
    """Verify the product_releases table was created correctly."""

    def test_table_exists(self, db_session: Session):
        inspector = inspect(db_session.bind)
        assert "product_releases" in inspector.get_table_names()

    def test_columns_exist(self, db_session: Session):
        inspector = inspect(db_session.bind)
        columns = {c["name"] for c in inspector.get_columns("product_releases")}
        expected = {
            "id", "uuid", "product_id", "version", "release_channel", "platform",
            "release_notes", "download_url", "sha256_checksum", "file_size",
            "minimum_supported_version", "force_update", "published",
            "published_at", "created_at", "updated_at",
        }
        assert expected.issubset(columns), f"Missing columns: {expected - columns}"

    def test_indexes_exist(self, db_session: Session):
        inspector = inspect(db_session.bind)
        indexes = {i["name"] for i in inspector.get_indexes("product_releases")}
        expected = {
            "ix_product_releases_uuid",
            "ix_product_releases_product_id",
            "ix_product_releases_version",
            "ix_product_releases_release_channel",
            "ix_product_releases_platform",
            "ix_product_releases_published",
            "ix_product_releases_published_at",
            "ix_product_releases_product_channel_published",
        }
        assert expected.issubset(indexes), f"Missing indexes: {expected - indexes}"


# ── Admin CRUD Tests ──────────────────────────────────────────


class TestAdminCreateRelease:
    """POST /admin/api/releases"""

    def test_create_release(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        db_session.commit()

        resp = api_client.post(
            "/admin/api/product-releases",
            json={
                "product_id": product.id,
                "version": "2.0.0",
                "release_channel": "STABLE",
                "platform": "WINDOWS_X64",
                "release_notes": "New major version",
                "download_url": "https://example.com/v2.exe",
                "sha256_checksum": "b" * 64,
                "file_size": 60000000,
                "force_update": False,
                "published": False,
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["version"] == "2.0.0"
        assert data["release_channel"] == "STABLE"
        assert data["platform"] == "WINDOWS_X64"
        assert data["published"] is False
        assert data["uuid"] is not None
        assert data["product_code"] == "optimizer"

    def test_create_release_invalid_channel(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        db_session.commit()

        resp = api_client.post(
            "/admin/api/product-releases",
            json={
                "product_id": product.id,
                "version": "1.0.0",
                "release_channel": "INVALID",
                "platform": "WINDOWS_X64",
            },
        )
        assert resp.status_code == 400

    def test_create_release_invalid_platform(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        db_session.commit()

        resp = api_client.post(
            "/admin/api/product-releases",
            json={
                "product_id": product.id,
                "version": "1.0.0",
                "release_channel": "STABLE",
                "platform": "INVALID",
            },
        )
        assert resp.status_code == 400

    def test_create_release_product_not_found(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.post(
            "/admin/api/product-releases",
            json={
                "product_id": 99999,
                "version": "1.0.0",
            },
        )
        assert resp.status_code == 400

    def test_create_release_unauthorized(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()
        resp = api_client.post(
            "/admin/api/product-releases",
            json={"product_id": product.id, "version": "1.0.0"},
        )
        assert resp.status_code == 401


class TestAdminGetRelease:
    """GET /admin/api/releases/{id}"""

    def test_get_release(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        release = _create_release(db_session, product.id, version="1.5.0")
        db_session.commit()

        resp = api_client.get(f"/admin/api/product-releases/{release.id}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["version"] == "1.5.0"
        assert data["uuid"] == release.uuid

    def test_get_release_not_found(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.get("/admin/api/product-releases/99999")
        assert resp.status_code == 404

    def test_get_release_unauthorized(self, api_client: TestClient):
        resp = api_client.get("/admin/api/product-releases/1")
        assert resp.status_code == 401


class TestAdminListReleases:
    """GET /admin/api/releases"""

    def test_list_releases(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0")
        _create_release(db_session, product.id, version="2.0.0")
        db_session.commit()

        resp = api_client.get("/admin/api/product-releases")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 2
        assert len(data["items"]) >= 2

    def test_list_releases_filter_by_product(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0")
        db_session.commit()

        resp = api_client.get(f"/admin/api/product-releases?product_id={product.id}")
        assert resp.status_code == 200
        data = resp.json()
        assert all(item["product_id"] == product.id for item in data["items"])

    def test_list_releases_filter_by_channel(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0", channel="STABLE")
        _create_release(db_session, product.id, version="2.0.0", channel="BETA")
        db_session.commit()

        resp = api_client.get("/admin/api/product-releases?release_channel=STABLE")
        assert resp.status_code == 200
        data = resp.json()
        assert all(item["release_channel"] == "STABLE" for item in data["items"])

    def test_list_releases_filter_by_platform(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0", platform="WINDOWS_X64")
        _create_release(db_session, product.id, version="2.0.0", platform="MAC_ARM")
        db_session.commit()

        resp = api_client.get("/admin/api/product-releases?platform=WINDOWS_X64")
        assert resp.status_code == 200
        data = resp.json()
        assert all(item["platform"] == "WINDOWS_X64" for item in data["items"])

    def test_list_releases_filter_by_published(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0", published=True)
        _create_release(db_session, product.id, version="2.0.0", published=False)
        db_session.commit()

        resp = api_client.get("/admin/api/product-releases?published=true")
        assert resp.status_code == 200
        data = resp.json()
        assert all(item["published"] is True for item in data["items"])

    def test_list_releases_unauthorized(self, api_client: TestClient):
        resp = api_client.get("/admin/api/product-releases")
        assert resp.status_code == 401


class TestAdminUpdateRelease:
    """PUT /admin/api/releases/{id}"""

    def test_update_release(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        release = _create_release(db_session, product.id, version="1.0.0", published=False)
        db_session.commit()

        resp = api_client.put(
            f"/admin/api/product-releases/{release.id}",
            json={"version": "1.1.0", "release_notes": "Updated notes"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["version"] == "1.1.0"
        assert data["release_notes"] == "Updated notes"

    def test_update_release_not_found(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.put("/admin/api/product-releases/99999", json={"version": "2.0.0"})
        assert resp.status_code == 404

    def test_update_release_unauthorized(self, api_client: TestClient):
        resp = api_client.put("/admin/api/product-releases/1", json={"version": "2.0.0"})
        assert resp.status_code == 401


class TestAdminDeleteRelease:
    """DELETE /admin/api/releases/{id}"""

    def test_delete_release(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        release = _create_release(db_session, product.id, version="1.0.0")
        db_session.commit()

        resp = api_client.delete(f"/admin/api/product-releases/{release.id}")
        assert resp.status_code == 200

        # Verify it's gone
        resp2 = api_client.get(f"/admin/api/product-releases/{release.id}")
        assert resp2.status_code == 404

    def test_delete_release_not_found(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.delete("/admin/api/product-releases/99999")
        assert resp.status_code == 404

    def test_delete_release_unauthorized(self, api_client: TestClient):
        resp = api_client.delete("/admin/api/product-releases/1")
        assert resp.status_code == 401


class TestAdminPublishRelease:
    """POST /admin/api/releases/{id}/publish"""

    def test_publish_release(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        release = _create_release(db_session, product.id, version="1.0.0", published=False)
        db_session.commit()

        resp = api_client.post(f"/admin/api/product-releases/{release.id}/publish")
        assert resp.status_code == 200
        data = resp.json()
        assert data["published"] is True
        assert data["published_at"] is not None

    def test_publish_release_not_found(self, api_client: TestClient):
        _login(api_client)
        resp = api_client.post("/admin/api/product-releases/99999/publish")
        assert resp.status_code == 404

    def test_publish_release_unauthorized(self, api_client: TestClient):
        resp = api_client.post("/admin/api/product-releases/1/publish")
        assert resp.status_code == 401


# ── Customer Manifest Tests ───────────────────────────────────


class TestCustomerManifest:
    """GET /api/products/{code}/manifest"""

    def test_manifest_returns_latest_stable(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0", published=True)
        db_session.commit()

        resp = api_client.get("/api/products/optimizer/manifest")
        assert resp.status_code == 200
        data = resp.json()
        assert data["product_code"] == "optimizer"
        assert data["product_name"] == "AVS AI Shield : Security & PC Intelligence"
        assert data["current_version"] == "1.0.0"
        assert data["release_channel"] == "STABLE"
        assert data["platform"] == "WINDOWS_X64"
        assert data["download_url"] is not None
        assert data["sha256"] is not None
        assert data["force_update"] is False
        assert data["published_at"] is not None

    def test_manifest_404_no_published_release(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0", published=False)
        db_session.commit()

        resp = api_client.get("/api/products/optimizer/manifest")
        assert resp.status_code == 404

    def test_manifest_404_product_not_found(self, api_client: TestClient):
        resp = api_client.get("/api/products/nonexistent/manifest")
        assert resp.status_code == 404

    def test_manifest_404_no_releases_at_all(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        resp = api_client.get("/api/products/optimizer/manifest")
        assert resp.status_code == 404

    def test_manifest_unpublished_hidden(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        # Unpublished stable release should not be visible
        _create_release(db_session, product.id, version="2.0.0", published=False)
        # Published older stable release should be returned
        _create_release(db_session, product.id, version="1.0.0", published=True)
        db_session.commit()

        resp = api_client.get("/api/products/optimizer/manifest")
        assert resp.status_code == 200
        data = resp.json()
        assert data["current_version"] == "1.0.0"

    def test_manifest_only_stable_returned(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        # Published BETA release should not be returned from customer endpoint
        _create_release(
            db_session, product.id, version="3.0.0-beta",
            channel=ReleaseChannel.BETA.value, published=True,
        )
        _create_release(db_session, product.id, version="1.0.0", published=True)
        db_session.commit()

        resp = api_client.get("/api/products/optimizer/manifest")
        assert resp.status_code == 200
        data = resp.json()
        assert data["current_version"] == "1.0.0"
        assert data["release_channel"] == "STABLE"


# ── Latest Release Lookup & Semver Ordering ───────────────────


class TestLatestReleaseLookup:
    """Test the ReleaseService.get_latest_stable_release method."""

    def test_latest_by_published_at(self, db_session: Session):
        product = _seed_product(db_session)
        old = _create_release(
            db_session, product.id, version="1.0.0",
            published_at=datetime.now(timezone.utc) - timedelta(days=10),
        )
        new = _create_release(
            db_session, product.id, version="2.0.0",
            published_at=datetime.now(timezone.utc),
        )
        db_session.commit()

        from app.customer.release_service import ReleaseService
        latest = ReleaseService.get_latest_stable_release(db_session, product.id)
        assert latest is not None
        assert latest.version == "2.0.0"

    def test_semver_ordering(self, db_session: Session):
        """When multiple published stable releases exist, the highest semver wins."""
        product = _seed_product(db_session)
        now = datetime.now(timezone.utc)
        # Create releases with same published_at but different versions
        _create_release(db_session, product.id, version="1.10.0", published_at=now)
        _create_release(db_session, product.id, version="1.9.0", published_at=now)
        _create_release(db_session, product.id, version="2.0.0", published_at=now)
        db_session.commit()

        from app.customer.release_service import ReleaseService
        latest = ReleaseService.get_latest_stable_release(db_session, product.id)
        assert latest is not None
        assert latest.version == "2.0.0"

    def test_semver_ordering_double_digits(self, db_session: Session):
        """Verify 1.10.0 > 1.9.0 (not string comparison)."""
        product = _seed_product(db_session)
        now = datetime.now(timezone.utc)
        _create_release(db_session, product.id, version="1.9.0", published_at=now)
        _create_release(db_session, product.id, version="1.10.0", published_at=now)
        db_session.commit()

        from app.customer.release_service import ReleaseService
        latest = ReleaseService.get_latest_stable_release(db_session, product.id)
        assert latest is not None
        assert latest.version == "1.10.0"

    def test_no_stable_release(self, db_session: Session):
        product = _seed_product(db_session)
        _create_release(
            db_session, product.id, version="1.0.0",
            channel=ReleaseChannel.BETA.value, published=True,
        )
        db_session.commit()

        from app.customer.release_service import ReleaseService
        latest = ReleaseService.get_latest_stable_release(db_session, product.id)
        assert latest is None

    def test_no_published_release(self, db_session: Session):
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0", published=False)
        db_session.commit()

        from app.customer.release_service import ReleaseService
        latest = ReleaseService.get_latest_stable_release(db_session, product.id)
        assert latest is None

    def test_filter_by_platform(self, db_session: Session):
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0", platform=Platform.WINDOWS_X64.value)
        _create_release(db_session, product.id, version="2.0.0", platform=Platform.MAC_ARM.value)
        db_session.commit()

        from app.customer.release_service import ReleaseService
        latest = ReleaseService.get_latest_stable_release(db_session, product.id, platform=Platform.MAC_ARM.value)
        assert latest is not None
        assert latest.version == "2.0.0"
        assert latest.platform == Platform.MAC_ARM.value


# ── Multiple Versions / Platforms / Channels ──────────────────


class TestMultipleVariants:
    """Test that multiple versions, platforms, and channels coexist."""

    def test_multiple_versions(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0", published=True)
        _create_release(db_session, product.id, version="1.1.0", published=True)
        _create_release(db_session, product.id, version="2.0.0", published=True)
        db_session.commit()

        resp = api_client.get("/admin/api/product-releases")
        assert resp.status_code == 200
        versions = {item["version"] for item in resp.json()["items"]}
        assert "1.0.0" in versions
        assert "1.1.0" in versions
        assert "2.0.0" in versions

    def test_multiple_platforms(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0", platform=Platform.WINDOWS_X64.value)
        _create_release(db_session, product.id, version="1.0.0", platform=Platform.WINDOWS_ARM64.value)
        _create_release(db_session, product.id, version="1.0.0", platform=Platform.MAC_ARM.value)
        db_session.commit()

        resp = api_client.get("/admin/api/product-releases")
        assert resp.status_code == 200
        platforms = {item["platform"] for item in resp.json()["items"]}
        assert "WINDOWS_X64" in platforms
        assert "WINDOWS_ARM64" in platforms
        assert "MAC_ARM" in platforms

    def test_multiple_channels(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        _create_release(db_session, product.id, version="1.0.0", channel=ReleaseChannel.STABLE.value)
        _create_release(db_session, product.id, version="2.0.0", channel=ReleaseChannel.BETA.value)
        _create_release(db_session, product.id, version="3.0.0", channel=ReleaseChannel.ALPHA.value)
        db_session.commit()

        resp = api_client.get("/admin/api/product-releases")
        assert resp.status_code == 200
        channels = {item["release_channel"] for item in resp.json()["items"]}
        assert "STABLE" in channels
        assert "BETA" in channels
        assert "ALPHA" in channels


# ── Seed Validation ───────────────────────────────────────────


class TestSeedValidation:
    """Verify the seed data was created correctly."""

    def test_seed_release_exists(self, db_session: Session):
        from app.customer.seed import seed_products
        seed_products(db_session)

        from sqlalchemy import select as sa_select

        product = db_session.execute(
            sa_select(Product).where(Product.internal_code == "optimizer")
        ).scalar_one_or_none()
        assert product is not None

        release = db_session.execute(
            sa_select(ProductRelease).where(
                ProductRelease.product_id == product.id,
                ProductRelease.version == "1.0.0",
                ProductRelease.release_channel == ReleaseChannel.STABLE.value,
                ProductRelease.platform == Platform.WINDOWS_X64.value,
            )
        ).scalar_one_or_none()
        assert release is not None
        assert release.published is True
        assert release.release_notes == "Initial public release."
        assert release.download_url is not None
        assert release.sha256_checksum is not None

    def test_seed_manifest_works(self, api_client: TestClient, db_session: Session):
        """The seed data should produce a valid manifest response."""
        # Seed data is created by conftest's _run_migrations -> seed_products
        # But tables are cleaned after each test, so we need to re-seed
        from app.customer.seed import seed_products
        seed_products(db_session)

        resp = api_client.get("/api/products/optimizer/manifest")
        assert resp.status_code == 200
        data = resp.json()
        assert data["product_code"] == "optimizer"
        assert data["current_version"] == "1.0.0"
        assert data["release_channel"] == "STABLE"
        assert data["platform"] == "WINDOWS_X64"
        assert data["release_notes"] == "Initial public release."


# ── State Update Tests ────────────────────────────────────────


class TestStateUpdates:
    """Verify state transitions are correctly reflected."""

    def test_publish_sets_published_at(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        release = _create_release(db_session, product.id, version="1.0.0", published=False)
        db_session.commit()

        assert release.published_at is None

        resp = api_client.post(f"/admin/api/product-releases/{release.id}/publish")
        assert resp.status_code == 200
        data = resp.json()
        assert data["published"] is True
        assert data["published_at"] is not None

    def test_update_version(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        release = _create_release(db_session, product.id, version="1.0.0")
        db_session.commit()

        resp = api_client.put(
            f"/admin/api/product-releases/{release.id}",
            json={"version": "1.0.1", "force_update": True},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["version"] == "1.0.1"
        assert data["force_update"] is True

    def test_update_published_to_unpublished(self, api_client: TestClient, db_session: Session):
        _login(api_client)
        product = _seed_product(db_session)
        release = _create_release(db_session, product.id, version="1.0.0", published=True)
        db_session.commit()

        resp = api_client.put(
            f"/admin/api/product-releases/{release.id}",
            json={"published": False},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["published"] is False
        assert data["published_at"] is None

        # Manifest should now 404
        resp2 = api_client.get("/api/products/optimizer/manifest")
        assert resp2.status_code == 404
