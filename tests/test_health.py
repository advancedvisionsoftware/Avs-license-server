"""Tests for the AVS License Server root and health endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_root() -> None:
    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "AVS License Server"
    assert body["version"] == "1.0.0"
    assert body["status"] == "running"


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] in ("healthy", "degraded")
    assert "database_connected" in body
    assert "migration_version" in body
    assert "version" in body
    assert body["version"] == "1.0.0"
