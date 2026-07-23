"""Tests for the Release Management & Auto-Update system.

Covers: Release CRUD, publish, rollback, update check, version comparison,
download tracking, SHA256 verification, channel filtering, architecture
filtering, force upgrade, critical update, dashboard stats, analytics,
SDK update flow, auth protection, and HTML pages.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.product import Product
from app.models.release import Release, ReleaseDownload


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


def _seed_release(session: Session, product: Product, **kwargs) -> Release:
    defaults = dict(
        product_id=product.id,
        version="1.0.0",
        build_number="100",
        channel="stable",
        release_date=datetime.now(timezone.utc) - timedelta(days=10),
        minimum_supported_version="0.9.0",
        force_upgrade=False,
        critical_update=False,
        download_url="https://example.com/download/setup.exe",
        sha256_checksum="a" * 64,
        installer_size=52428800,
        release_notes="Initial release",
        windows_version_support="Windows 10+",
        architecture="x64",
        status="published",
    )
    defaults.update(kwargs)
    r = Release(**defaults)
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
        "/admin/api/releases",
        data={
            "product_id": p.id,
            "version": "2.0.0",
            "build_number": "200",
            "channel": "stable",
            "architecture": "x64",
            "status": "draft",
            "download_url": "https://example.com/v2.exe",
            "sha256_checksum": "b" * 64,
            "installer_size": "60000000",
            "release_notes": "Version 2.0",
            "windows_version_support": "Windows 11",
            "force_upgrade": "false",
            "critical_update": "false",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["version"] == "2.0.0"
    assert data["status"] == "draft"
    assert data["channel"] == "stable"


def test_create_release_invalid_channel(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    db_session.commit()
    _login(api_client)
    resp = api_client.post(
        "/admin/api/releases",
        data={"product_id": p.id, "version": "1.0.0", "channel": "invalid"},
    )
    assert resp.status_code == 400
    assert "Invalid channel" in resp.json()["detail"]


def test_create_release_invalid_status(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    db_session.commit()
    _login(api_client)
    resp = api_client.post(
        "/admin/api/releases",
        data={"product_id": p.id, "version": "1.0.0", "status": "invalid"},
    )
    assert resp.status_code == 400
    assert "Invalid status" in resp.json()["detail"]


def test_create_release_invalid_architecture(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    db_session.commit()
    _login(api_client)
    resp = api_client.post(
        "/admin/api/releases",
        data={"product_id": p.id, "version": "1.0.0", "architecture": "invalid"},
    )
    assert resp.status_code == 400
    assert "Invalid architecture" in resp.json()["detail"]


def test_create_release_duplicate(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    _seed_release(db_session, p, version="1.5.0", channel="stable")
    db_session.commit()
    _login(api_client)
    resp = api_client.post(
        "/admin/api/releases",
        data={"product_id": p.id, "version": "1.5.0", "channel": "stable"},
    )
    assert resp.status_code == 400
    assert "already exists" in resp.json()["detail"]


def test_create_release_product_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.post(
        "/admin/api/releases",
        data={"product_id": 9999, "version": "1.0.0"},
    )
    assert resp.status_code == 400
    assert "not found" in resp.json()["detail"]


def test_list_releases(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    _seed_release(db_session, p, version="1.0.0")
    _seed_release(db_session, p, version="2.0.0", channel="beta")
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/releases")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 2


def test_list_releases_filter_channel(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    _seed_release(db_session, p, version="1.0.0", channel="stable")
    _seed_release(db_session, p, version="2.0.0b", channel="beta")
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/releases?channel=beta")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["channel"] == "beta"


def test_list_releases_filter_status(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    _seed_release(db_session, p, version="1.0.0", status="published")
    _seed_release(db_session, p, version="1.1.0", status="draft")
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/releases?status_filter=draft")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["status"] == "draft"


def test_list_releases_filter_product(db_session: Session, api_client: TestClient):
    p1 = _seed_product(db_session, name="Product A", internal_code="AVS_A")
    p2 = _seed_product(db_session, name="Product B", internal_code="AVS_B")
    _seed_release(db_session, p1, version="1.0.0")
    _seed_release(db_session, p2, version="2.0.0")
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/releases?product_id={p1.id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["product_id"] == p1.id


def test_get_release(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="3.0.0")
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/releases/{r.id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["version"] == "3.0.0"


def test_get_release_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/api/releases/9999")
    assert resp.status_code == 404


def test_update_release(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="1.0.0", status="draft")
    db_session.commit()
    _login(api_client)
    resp = api_client.put(
        f"/admin/api/releases/{r.id}",
        data={"version": "1.0.1", "release_notes": "Updated notes"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["version"] == "1.0.1"
    assert data["release_notes"] == "Updated notes"


def test_update_release_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/releases/9999", data={"version": "x"})
    assert resp.status_code == 404


def test_delete_release_draft(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="1.0.0", status="draft")
    db_session.commit()
    _login(api_client)
    resp = api_client.delete(f"/admin/api/releases/{r.id}")
    assert resp.status_code == 200
    assert resp.json()["success"] is True


def test_delete_release_published_fails(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="1.0.0", status="published")
    db_session.commit()
    _login(api_client)
    resp = api_client.delete(f"/admin/api/releases/{r.id}")
    assert resp.status_code == 409


def test_delete_release_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.delete("/admin/api/releases/9999")
    assert resp.status_code == 404


# ── Publish ─────────────────────────────────────────────────


def test_publish_release(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="2.0.0", status="draft", download_url="https://example.com/v2.exe")
    db_session.commit()
    _login(api_client)
    resp = api_client.post(f"/admin/api/releases/{r.id}/publish")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "published"
    assert data["release_date"] is not None


def test_publish_release_no_url_fails(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="2.0.0", status="draft", download_url=None)
    db_session.commit()
    _login(api_client)
    resp = api_client.post(f"/admin/api/releases/{r.id}/publish")
    assert resp.status_code == 400
    assert "download URL" in resp.json()["detail"]


def test_publish_already_published_fails(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="1.0.0", status="published")
    db_session.commit()
    _login(api_client)
    resp = api_client.post(f"/admin/api/releases/{r.id}/publish")
    assert resp.status_code == 400


def test_publish_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.post("/admin/api/releases/9999/publish")
    assert resp.status_code == 404


# ── Rollback ────────────────────────────────────────────────


def test_rollback_release(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, current_version="2.0.0")
    old = _seed_release(db_session, p, version="1.0.0", status="published",
                        release_date=datetime.now(timezone.utc) - timedelta(days=30))
    new = _seed_release(db_session, p, version="2.0.0", status="published",
                        release_date=datetime.now(timezone.utc) - timedelta(days=1))
    db_session.commit()
    _login(api_client)
    resp = api_client.post(f"/admin/api/releases/{new.id}/rollback")
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_rolled_back"] is True
    assert data["status"] == "deprecated"
    # Product current_version should revert to old
    db_session.refresh(p)
    assert p.current_version == "1.0.0"


def test_rollback_only_published(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="1.0.0", status="draft")
    db_session.commit()
    _login(api_client)
    resp = api_client.post(f"/admin/api/releases/{r.id}/rollback")
    assert resp.status_code == 400


def test_rollback_not_found(db_session: Session, api_client: TestClient):
    _login(api_client)
    resp = api_client.post("/admin/api/releases/9999/rollback")
    assert resp.status_code == 404


# ── Update Check API ────────────────────────────────────────


def test_update_check_available(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_CHECK")
    _seed_release(db_session, p, version="2.0.0", channel="stable", status="published")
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
    _seed_release(db_session, p, version="1.0.0", channel="stable", status="published")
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
    assert resp.status_code == 200
    data = resp.json()
    assert data["product_found"] is False
    assert data["update_available"] is False


def test_update_check_channel_filter(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_CH")
    _seed_release(db_session, p, version="1.0.0", channel="stable", status="published")
    _seed_release(db_session, p, version="2.0.0b", channel="beta", status="published")
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_CH", "current_version": "0.9.0", "channel": "beta"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["update_available"] is True
    assert data["latest_version"] == "2.0.0b"
    assert data["channel"] == "beta"


def test_update_check_skips_rolled_back(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_RB")
    _seed_release(db_session, p, version="1.0.0", channel="stable", status="published",
                  release_date=datetime.now(timezone.utc) - timedelta(days=30))
    bad = _seed_release(db_session, p, version="2.0.0", channel="stable", status="published",
                        release_date=datetime.now(timezone.utc) - timedelta(days=1))
    bad.is_rolled_back = True
    bad.status = "deprecated"
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_RB", "current_version": "0.9.0"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["latest_version"] == "1.0.0"


def test_update_check_force_upgrade(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_FU")
    _seed_release(db_session, p, version="2.0.0", channel="stable", status="published",
                  force_upgrade=True)
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_FU", "current_version": "1.0.0"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["update_available"] is True
    assert data["force_upgrade"] is True


def test_update_check_critical_update(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_CRIT")
    _seed_release(db_session, p, version="2.0.0", channel="stable", status="published",
                  critical_update=True)
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_CRIT", "current_version": "1.0.0"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["critical"] is True


def test_update_check_min_version_force_upgrade(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_MINVER")
    _seed_release(db_session, p, version="2.0.0", channel="stable", status="published",
                  minimum_supported_version="1.5.0")
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_MINVER", "current_version": "1.0.0"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["update_available"] is True
    assert data["force_upgrade"] is True


def test_update_check_architecture_filter(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_ARCH")
    _seed_release(db_session, p, version="1.0.0", channel="stable", status="published",
                  architecture="arm64")
    _seed_release(db_session, p, version="2.0.0", channel="stable", status="published",
                  architecture="x64")
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_ARCH", "current_version": "0.9.0", "architecture": "arm64"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["latest_version"] == "1.0.0"


def test_update_check_both_architecture(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_BOTH")
    _seed_release(db_session, p, version="2.0.0", channel="stable", status="published",
                  architecture="both")
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_BOTH", "current_version": "1.0.0", "architecture": "arm64"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["update_available"] is True
    assert data["latest_version"] == "2.0.0"


# ── Download Tracking ───────────────────────────────────────


def test_download_tracking(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_DL")
    r = _seed_release(db_session, p, version="1.0.0", status="published",
                      download_url="https://example.com/setup.exe",
                      installer_size=1000)
    db_session.commit()
    resp = api_client.get(
        f"/api/update/download/{r.id}",
        params={"device_fingerprint": "fp-test-001"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"] == "https://example.com/setup.exe"

    # Verify tracking
    db_session.refresh(r)
    assert r.download_count == 1
    assert r.unique_download_count == 1
    assert r.bandwidth_used == 1000


def test_download_tracking_unique(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_DLU")
    r = _seed_release(db_session, p, version="1.0.0", status="published",
                      download_url="https://example.com/setup.exe",
                      installer_size=500)
    db_session.commit()
    # Same device downloads twice
    api_client.get(f"/api/update/download/{r.id}", params={"device_fingerprint": "fp-same"},
                   follow_redirects=False)
    api_client.get(f"/api/update/download/{r.id}", params={"device_fingerprint": "fp-same"},
                   follow_redirects=False)
    db_session.refresh(r)
    assert r.download_count == 2
    assert r.unique_download_count == 1


def test_download_release_not_found(db_session: Session, api_client: TestClient):
    resp = api_client.get("/api/update/download/9999", follow_redirects=False)
    assert resp.status_code == 404


def test_download_release_not_published(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_DNP")
    r = _seed_release(db_session, p, version="1.0.0", status="draft",
                      download_url="https://example.com/setup.exe")
    db_session.commit()
    resp = api_client.get(f"/api/update/download/{r.id}", follow_redirects=False)
    assert resp.status_code == 403


# ── Release Stats ───────────────────────────────────────────


def test_release_stats(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session)
    r = _seed_release(db_session, p, version="1.0.0", status="published",
                      installer_size=1000)
    dl = ReleaseDownload(release_id=r.id, device_fingerprint="fp-1", download_status="completed")
    db_session.add(dl)
    dl2 = ReleaseDownload(release_id=r.id, device_fingerprint="fp-2", download_status="failed")
    db_session.add(dl2)
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/releases/{r.id}/stats")
    assert resp.status_code == 200
    data = resp.json()
    assert data["downloads"] == 2
    assert data["unique_downloads"] == 2
    assert data["completed_downloads"] == 1
    assert data["failed_downloads"] == 1


def test_product_release_stats(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, name="Stats Product", internal_code="AVS_PRS")
    _seed_release(db_session, p, version="1.0.0", channel="stable", status="published")
    _seed_release(db_session, p, version="2.0.0b", channel="beta", status="published")
    _seed_release(db_session, p, version="3.0.0", channel="stable", status="draft")
    db_session.commit()
    _login(api_client)
    resp = api_client.get(f"/admin/api/products/{p.id}/release-stats")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_releases"] == 3
    assert data["published_releases"] == 2
    assert data["draft_releases"] == 1
    assert data["current_stable"] == "1.0.0"
    assert data["latest_beta"] == "2.0.0b"


def test_release_dashboard_stats(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, name="Dash Product", internal_code="AVS_RDS")
    _seed_release(db_session, p, version="1.0.0", status="published")
    _seed_release(db_session, p, version="2.0.0", status="draft", critical_update=True)
    _seed_release(db_session, p, version="1.5.0", status="published", critical_update=True)
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/releases/stats/overview")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_releases"] == 3
    assert data["published_releases"] == 2
    assert data["draft_releases"] == 1
    assert data["critical_updates_pending"] == 1  # Only published + critical


def test_release_analytics(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_RA")
    _seed_release(db_session, p, version="1.0.0", channel="stable", status="published",
                  download_count=100)
    _seed_release(db_session, p, version="2.0.0b", channel="beta", status="published",
                  download_count=50)
    db_session.commit()
    _login(api_client)
    resp = api_client.get("/admin/api/releases/analytics")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["channel_stats"]) == 2
    assert len(data["version_distribution"]) == 2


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
    resp = api_client.get("/admin/api/releases")
    assert resp.status_code == 401


def test_release_create_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.post("/admin/api/releases", data={"product_id": 1, "version": "1.0.0"})
    assert resp.status_code == 401


def test_release_publish_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.post("/admin/api/releases/1/publish")
    assert resp.status_code == 401


def test_release_rollback_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.post("/admin/api/releases/1/rollback")
    assert resp.status_code == 401


def test_release_delete_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.delete("/admin/api/releases/1")
    assert resp.status_code == 401


def test_release_stats_requires_auth(db_session: Session, api_client: TestClient):
    resp = api_client.get("/admin/api/releases/stats/overview")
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
    assert "Release Management" in resp.text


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
    _seed_release(db_session, p, version="1.0.0", status="published")
    db_session.commit()
    resp = api_client.get(
        "/api/update/check",
        params={"product_code": "AVS_PUBLIC", "current_version": "0.9.0"},
    )
    assert resp.status_code == 200


def test_update_download_no_auth_required(db_session: Session, api_client: TestClient):
    p = _seed_product(db_session, internal_code="AVS_PUBDL")
    r = _seed_release(db_session, p, version="1.0.0", status="published",
                      download_url="https://example.com/setup.exe")
    db_session.commit()
    resp = api_client.get(f"/api/update/download/{r.id}", follow_redirects=False)
    assert resp.status_code == 302
