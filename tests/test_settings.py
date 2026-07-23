"""Tests for the Settings admin page and API."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _login(client: TestClient) -> None:
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=False,
    )


# ── HTML Page ───────────────────────────────────────────────


def test_settings_page_requires_auth(api_client: TestClient):
    resp = api_client.get("/admin/settings", follow_redirects=False)
    assert resp.status_code == 302
    assert "/admin/login" in resp.headers["location"]


def test_settings_page_loads(api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/settings")
    assert resp.status_code == 200
    assert "Settings" in resp.text


# ── API: GET settings ───────────────────────────────────────


def test_get_settings_requires_auth(api_client: TestClient):
    resp = api_client.get("/admin/api/settings")
    assert resp.status_code == 401


def test_get_settings(api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/api/settings")
    assert resp.status_code == 200
    data = resp.json()
    assert "application" in data
    assert "admin" in data
    assert "database" in data
    assert "storage" in data
    assert "system" in data
    assert data["application"]["app_name"] == "AVS License Server"
    assert data["admin"]["username"] == "admin"
    assert data["storage"]["backend"] == "local"


# ── API: PUT app settings ───────────────────────────────────


def test_update_app_settings_requires_auth(api_client: TestClient):
    resp = api_client.put("/admin/api/settings/app", data={"app_name": "Test"})
    assert resp.status_code == 401


def test_update_app_settings(api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/settings/app", data={"app_name": "New Name", "log_level": "DEBUG"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert "app_name" in str(data["changes"])
    assert "log_level" in str(data["changes"])


def test_update_app_settings_invalid_log_level(api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/settings/app", data={"log_level": "INVALID"})
    assert resp.status_code == 400
    assert "Invalid log level" in resp.json()["detail"]


def test_update_app_settings_no_changes(api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/settings/app", data={})
    assert resp.status_code == 400
    assert "No changes" in resp.json()["detail"]


# ── API: PUT admin credentials ──────────────────────────────


def test_update_admin_credentials_requires_auth(api_client: TestClient):
    resp = api_client.put("/admin/api/settings/admin-credentials", data={"username": "newadmin"})
    assert resp.status_code == 401


def test_update_admin_credentials(api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/settings/admin-credentials", data={"username": "newadmin", "password": "newpass"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert "username" in str(data["changes"])
    assert "password" in str(data["changes"])


def test_update_admin_credentials_no_changes(api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/settings/admin-credentials", data={})
    assert resp.status_code == 400
    assert "No changes" in resp.json()["detail"]


# ── API: Test storage ───────────────────────────────────────


def test_test_storage_requires_auth(api_client: TestClient):
    resp = api_client.post("/admin/api/settings/storage/test")
    assert resp.status_code == 401


def test_test_storage_local(api_client: TestClient):
    _login(api_client)
    resp = api_client.post("/admin/api/settings/storage/test")
    assert resp.status_code == 200
    data = resp.json()
    assert data["backend"] == "local"
    assert "connected" in data
    assert "message" in data
