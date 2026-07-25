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


# ── API: GET all settings ───────────────────────────────────


def test_get_all_settings_requires_auth(api_client: TestClient):
    resp = api_client.get("/admin/api/settings")
    assert resp.status_code == 401


def test_get_all_settings(api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/api/settings")
    assert resp.status_code == 200
    data = resp.json()
    assert "general" in data
    assert "branding" in data
    assert "license_defaults" in data
    assert "product_defaults" in data
    assert "update" in data
    assert "email" in data
    assert "storage" in data
    assert "security" in data
    assert "logging" in data
    assert "backup" in data
    assert "feature_flags" in data
    assert data["general"]["company_name"]["value"] == "Advanced Vision Software LLC"
    assert data["feature_flags"]["avs_pc_optimizer_enabled"]["value"] is True


# ── API: GET settings by category ───────────────────────────


def test_get_settings_category_requires_auth(api_client: TestClient):
    resp = api_client.get("/admin/api/settings/general")
    assert resp.status_code == 401


def test_get_settings_category(api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/api/settings/branding")
    assert resp.status_code == 200
    data = resp.json()
    assert "admin_portal_name" in data
    assert "logo_url" in data
    assert data["admin_portal_name"]["value_type"] == "string"


def test_get_settings_unknown_category(api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/api/settings/nonexistent")
    assert resp.status_code == 404


# ── API: PUT settings by category ───────────────────────────


def test_update_settings_requires_auth(api_client: TestClient):
    resp = api_client.put("/admin/api/settings/general", data={"company_name": "Test Co"})
    assert resp.status_code == 401


def test_update_settings(api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/settings/general", data={"company_name": "New Co Inc"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert "general.company_name" in data["changed"]

    resp2 = api_client.get("/admin/api/settings/general")
    assert resp2.json()["company_name"]["value"] == "New Co Inc"


def test_update_settings_no_changes(api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/settings/general", data={})
    assert resp.status_code == 200
    assert resp.json()["message"] == "No changes"


def test_update_settings_unknown_category(api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/settings/nonexistent", data={"key": "val"})
    assert resp.status_code == 400


def test_update_settings_unknown_key(api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/settings/general", data={"unknown_key": "val"})
    assert resp.status_code == 400


def test_update_bool_setting(api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/settings/feature_flags", data={"avs_vpn_enabled": "true"})
    assert resp.status_code == 200
    resp2 = api_client.get("/admin/api/settings/feature_flags")
    assert resp2.json()["avs_vpn_enabled"]["value"] is True


def test_update_int_setting(api_client: TestClient):
    _login(api_client)
    resp = api_client.put("/admin/api/settings/license_defaults", data={"default_trial_days": "60"})
    assert resp.status_code == 200
    resp2 = api_client.get("/admin/api/settings/license_defaults")
    assert resp2.json()["default_trial_days"]["value"] == 60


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


# ── API: Test email ─────────────────────────────────────────


def test_test_email_requires_auth(api_client: TestClient):
    resp = api_client.post("/admin/api/settings/email/test")
    assert resp.status_code == 401


def test_test_email_unconfigured(api_client: TestClient):
    _login(api_client)
    resp = api_client.post("/admin/api/settings/email/test")
    assert resp.status_code == 200
    data = resp.json()
    assert "configured" in data
    assert "message" in data


# ── Public Settings API ─────────────────────────────────────


def test_public_branding(api_client: TestClient):
    resp = api_client.get("/api/settings/branding")
    assert resp.status_code == 200
    data = resp.json()
    assert "brand_name" in data
    assert "company_name" in data
    assert "logo_url" in data
    assert "support_email" in data


def test_public_defaults(api_client: TestClient):
    resp = api_client.get("/api/settings/defaults")
    assert resp.status_code == 200
    data = resp.json()
    assert "license_defaults" in data
    assert "product_defaults" in data
    assert "update" in data
    assert data["license_defaults"]["default_trial_days"] == 30


def test_public_feature_flags(api_client: TestClient):
    resp = api_client.get("/api/settings/features")
    assert resp.status_code == 200
    data = resp.json()
    assert "avs_pc_optimizer_enabled" in data
    assert data["avs_pc_optimizer_enabled"] is True
    assert data["avs_vpn_enabled"] is False


# ── Migration / Database ────────────────────────────────────


def test_settings_table_exists(api_client: TestClient):
    _login(api_client)
    resp = api_client.get("/admin/api/settings")
    assert resp.status_code == 200
    assert len(resp.json()) == 11


def test_settings_seed_idempotent(api_client: TestClient):
    _login(api_client)
    resp1 = api_client.get("/admin/api/settings")
    assert resp1.status_code == 200
    data1 = resp1.json()
    resp2 = api_client.get("/admin/api/settings")
    data2 = resp2.json()
    assert data1 == data2

