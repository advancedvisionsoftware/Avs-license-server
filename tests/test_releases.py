"""Tests for the Product Release Management system (new architecture).

Covers: Release CRUD, publish, update check API,
version comparison, auth protection, and HTML pages.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.product import Product
from app.models.product_release import Platform, ProductRelease, ReleaseChannel


# ── Helpers ─────────────────────────────────────────────────


def _seed_product(session: Session, **kwargs) -> Product:
    defaults = dict(
        name="AVS PC Optimizer",
        internal_code="AVS_PCOPT",
        display_name="PC Optimizer",
        description="Optimize your PC",
        current_version="1.0.0",
        minimum_version="0.9.0",
        latest_version="1.2.0",
        force_upgrade_version="0.8.0",
        website="https://avs.example.com/pcopt",
        support_email="support@avs.example.com",
        icon="/icons/pcopt.png",
        status="active",
    )
    defaults.update(kwargs)
    p = Product(**defaults)
    session.add(p)
    session.flush()
    return p


def _seed_release(session: Session, product: Product, **kwargs) -> ProductRelease:
    defaults = dict(
        product_id=product.id,
        version="1.0.0",
        release_channel=ReleaseChannel.STABLE.value,
        platform=Platform.WINDOWS_X64.value,
        release_notes="Initial release",
        download_url="https://example.com/download/setup.exe",
        sha256_checksum="a" * 64,
        file_size=52428800,
        minimum_supported_version="0.9.0",
        force_update=False,
        published=True,
        published_at=datetime.now(timezone.utc) - timedelta(days=10),
    )
    defaults.update(kwargs)
    r = ProductRelease(**defaults)
    session.add(r)
    session.flush()
    return r


def _login(client: TestClient) -> None:
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=False,
    )


# ── Release CRUD ────────────────────────────────────────────


def test_create_release(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    db_session.commit()
    _login(api_client)
    resp = api_client.post(
        "/admin/api/product-releases",
        json={
            "product_id": p.id,
            "version": "2.0.0",
            "release_channel": "STABLE",
            "platform": "WINDOWS_X64",
            "download_url": "https://example.com/v2.exe",
            "sha256_checksum": "b" * 64,
            "file_size": 60000000,
            "release_notes": "Version 2.0",
            "force_update": False,
            "published": False,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["version"] == "2.0.0"
    assert data["published"] is False
    assert data["release_channel"] == "STABLE"


def test_create_release_invalid_channel(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    db_session.commit()
    _login(api_client)
    resp = api_client.post(
        "/admin/api/product-releases",
        json={"product_id": p.id, "version": "1.0.0", "release_channel": "INVALID"},
    )
    assert resp.status_code == 400
    assert "Invalid release_channel" in resp.json()["detail"]


def test_create_release_invalid_platform(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    db_session.commit()
    _login(api_client)
    resp = api_client.post(
        "/admin/api/product-releases",
        json={"product_id": p.id, "version": "1.0.0", "platform": "INVALID"},
    )
    assert resp.status_code == 400
    assert "Invalid platform" in resp.json()["detail"]


def test_create_release_product_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.post(
        "/admin/api/product-releases",
        json={"product_id": 9999, "version": "1.0.0"},
    )
    assert resp.status_code == 400
    assert "not found" in resp.json()["detail"]


def test_list_releases(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    _seed_release(db_session, p, version="1.0.0")
    _seed_release(db_session, p, version="2.0.0", release_channel=ReleaseChannel.BETA.value)
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/product-releases")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 2


def test_list_releases_filter_channel(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    _seed_release(db_session, p, version="1.0.0", release_channel=ReleaseChannel.STABLE.value)
    _seed_release(db_session, p, version="2.0.0b", release_channel=ReleaseChannel.BETA.value)
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/product-releases?release_channel=BETA")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["release_channel"] == "BETA"


def test_list_releases_filter_published(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    _seed_release(db_session, p, version="1.0.0", published=True)
    _seed_release(db_session, p, version="1.1.0", published=False)
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/product-releases?published=false")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["published"] is False


def test_list_releases_filter_product(db_session: Session, api_client: TestClient):
    p1 = _seed_product(db_session, name="Product A", internal_code="AVS_A")
    p2 = _seed_product(db_session, name="Product B", internal_code="AVS_B")
    _seed_release(db_session, p1, version="1.0.0")
    _seed_release(db_session, p2, version="2.0.0")
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/product-releases?product_id={p1.id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["product_id"] == p1.id


def test_get_release(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="3.0.0")
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/product-releases/{r.id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["version"] == "3.0.0"


def test_get_release_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/api/product-releases/9999")
    assert resp.status_code == 404


def test_update_release(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="1.0.0", published=False)
    db_session.commit()
    _login(api_client)
    resp = api_client.put(
        f"/admin/api/product-releases/{r.id}",
        json={"version": "1.0.1", "release_notes": "Updated notes"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["version"] == "1.0.1"
    assert data["release_notes"] == "Updated notes"


def test_update_release_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/product-releases/9999", json={"version": "x"})
    assert resp.status_code == 404


def test_delete_release(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="1.0.0", published=False)
    db_session.commit()
    _login(api_client)
    resp = api_client.delete(f"/admin/api/product-releases/{r.id}")
    assert resp.status_code == 200
    assert resp.json()["success"] is True


def test_delete_release_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.delete("/admin/api/product-releases/9999")
    assert resp.status_code == 404


# ── Publish ─────────────────────────────────────────────────


def test_publish_release(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="2.0.0", published=False,
                      download_url="https://example.com/v2.exe")
    db_session.commit()
    _login(api_client)
    resp = api_client.post(f"/admin/api/product-releases/{r.id}/publish")
    assert resp.status_code == 200
    data = resp.json()
    assert data["published"] is True
    assert data["published_at"] is not None


def test_publish_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.post("/admin/api/product-releases/9999/publish")
    assert resp.status_code == 404


# ── Update Check API ────────────────────────────────────────


def test_update_check_available(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_CHECK")
    _seed_release(db_session, p, version="2.0.0", published=True)
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_CHECK", "current_version": "1.0.0"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["product_found"] is True
    assert data["update_available"] is True
    assert data["latest_version"] == "2.0.0"
    assert data["download_url"] is not None
    assert data["sha256"] is not None


def test_update_check_no_update(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_NOUPD")
    _seed_release(db_session, p, version="1.0.0", published=True)
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_NOUPD", "current_version": "1.0.0"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["update_available"] is False


def test_update_check_product_not_found(db_session: Session, api_client: TestClient):
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "NONEXISTENT", "current_version": "1.0.0"},
    )
    assert resp.status_code == 404
    data = resp.json()
    assert data["product_found"] is False
    assert data["update_available"] is False


def test_update_check_force_update(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_FU")
    _seed_release(db_session, p, version="2.0.0", published=True, force_update=True)
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_FU", "current_version": "1.0.0"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["update_available"] is True
    assert data["force_update"] is True


def test_update_check_min_version_force_update(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_MINVER")
    _seed_release(db_session, p, version="2.0.0", published=True,
                  minimum_supported_version="1.5.0")
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_MINVER", "current_version": "1.0.0"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["update_available"] is True


# ── Version Comparison ──────────────────────────────────────


def test_version_comparison_basic():
    from app.admin.service import _parse_version_tuple
    assert _parse_version_tuple("1.0.0") < _parse_version_tuple("2.0.0")
    assert _parse_version_tuple("1.0.0") < _parse_version_tuple("1.0.1")
    assert _parse_version_tuple("1.0.0") < _parse_version_tuple("1.1.0")
    assert _parse_version_tuple("2.0.0") > _parse_version_tuple("1.9.9")
    assert _parse_version_tuple("1.0.0") == _parse_version_tuple("1.0.0")


def test_version_comparison_complex():
    from app.admin.service import _parse_version_tuple
    assert _parse_version_tuple("10.0.0") > _parse_version_tuple("9.9.9")
    assert _parse_version_tuple("1.2.3") > _parse_version_tuple("1.2.2")
    assert _parse_version_tuple("1.2.10") > _parse_version_tuple("1.2.3")


# ── Auth Protection ─────────────────────────────────────────


def test_release_api_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.get("/admin/api/product-releases")
    assert resp.status_code == 401


def test_release_create_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.post("/admin/api/product-releases", json={"product_id": 1, "version": "1.0.0"})
    assert resp.status_code == 401


def test_release_publish_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.post("/admin/api/product-releases/1/publish")
    assert resp.status_code == 401


def test_release_delete_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.delete("/admin/api/product-releases/1")
    assert resp.status_code == 401


# ── HTML Pages ──────────────────────────────────────────────


def test_releases_page_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.get("/admin/releases", follow_redirects=False)
    assert resp.status_code == 302
    assert "/admin/login" in resp.headers["location"]


def test_releases_page_loads(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/releases")
    assert resp.status_code == 200


def test_release_detail_page_loads(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="1.0.0")
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/releases/{r.id}")
    assert resp.status_code == 200


# ── Update API is Public (no auth) ──────────────────────────


def test_update_check_no_auth_required(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_PUBLIC")
    _seed_release(db_session, p, version="1.0.0", published=True)
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_PUBLIC", "current_version": "0.9.0"},
    )
    assert resp.status_code == 200
