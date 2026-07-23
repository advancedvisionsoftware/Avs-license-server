"""Tests for the License API endpoints.

Covers: activation, duplicate activation, max devices, invalid key,
revoked, expired, deactivate, refresh, swagger, and health.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.license import License
from app.models.license_plan import LicensePlan
from app.models.user import User


# ── Helpers ─────────────────────────────────────────────────


def _seed_license(
    session: Session,
    *,
    email: str = "user@example.com",
    license_key: str = "AVS-TEST-0001",
    plan_name: str = "Monthly",
    duration_days: int | None = 30,
    max_devices: int = 2,
    is_active: bool = True,
    status: str = "inactive",
    activation_date: datetime | None = None,
    expiry_date: datetime | None = None,
    grace_expiry: datetime | None = None,
) -> tuple[User, LicensePlan, License]:
    """Seed a user + plan + license into the database and return them."""
    user = User(email=email, first_name="Test", last_name="User")
    session.add(user)
    session.flush()

    plan = LicensePlan(
        name=plan_name,
        duration_days=duration_days,
        max_devices=max_devices,
        is_active=is_active,
    )
    session.add(plan)
    session.flush()

    license_ = License(
        license_key=license_key,
        user_id=user.id,
        plan_id=plan.id,
        status=status,
        activation_date=activation_date,
        expiry_date=expiry_date,
        grace_expiry=grace_expiry,
    )
    session.add(license_)
    session.commit()

    return user, plan, license_


# ── Activate ────────────────────────────────────────────────


class TestActivate:
    def test_successful_activation(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session)
        response = api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-TEST-0001",
                "device_fingerprint": "fp-001",
                "device_name": "Office PC",
                "app_version": "1.0.0",
                "windows_version": "Windows 11",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["activation_success"] is True
        assert body["license_status"] == "active"
        assert body["edition"] == "Monthly"
        assert body["expiry"] is not None
        assert body["remaining_devices"] == 1

    def test_duplicate_activation_is_idempotent(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session)
        payload = {
            "email": "user@example.com",
            "license_key": "AVS-TEST-0001",
            "device_fingerprint": "fp-dup",
            "device_name": "Laptop",
        }
        r1 = api_client.post("/api/licenses/activate", json=payload)
        assert r1.status_code == 200
        assert r1.json()["activation_success"] is True

        r2 = api_client.post("/api/licenses/activate", json=payload)
        assert r2.status_code == 200
        assert r2.json()["activation_success"] is True

    def test_max_devices_reached(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session, license_key="AVS-MAX-0001", max_devices=1)
        api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-MAX-0001",
                "device_fingerprint": "fp-max-1",
            },
        )
        response = api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-MAX-0001",
                "device_fingerprint": "fp-max-2",
            },
        )
        assert response.status_code == 409
        assert response.json()["detail"]["error_code"] == "MAX_DEVICES_REACHED"

    def test_invalid_key(self, api_client: TestClient) -> None:
        response = api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-NOPE-9999",
                "device_fingerprint": "fp-xxx",
            },
        )
        assert response.status_code == 404
        assert response.json()["detail"]["error_code"] == "LICENSE_NOT_FOUND"

    def test_email_mismatch(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session, email="real@example.com")
        response = api_client.post(
            "/api/licenses/activate",
            json={
                "email": "wrong@example.com",
                "license_key": "AVS-TEST-0001",
                "device_fingerprint": "fp-mismatch",
            },
        )
        assert response.status_code == 403
        assert response.json()["detail"]["error_code"] == "EMAIL_MISMATCH"

    def test_revoked_license(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session, license_key="AVS-REV-0001", status="revoked")
        response = api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-REV-0001",
                "device_fingerprint": "fp-rev",
            },
        )
        assert response.status_code == 403
        assert response.json()["detail"]["error_code"] == "LICENSE_REVOKED"

    def test_expired_license(self, db_session: Session, api_client: TestClient) -> None:
        now = datetime.now(timezone.utc)
        _seed_license(
            db_session,
            license_key="AVS-EXP-0001",
            status="active",
            activation_date=now - timedelta(days=60),
            expiry_date=now - timedelta(days=30),
            grace_expiry=now - timedelta(days=1),
        )
        response = api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-EXP-0001",
                "device_fingerprint": "fp-exp",
            },
        )
        assert response.status_code == 403
        assert response.json()["detail"]["error_code"] == "LICENSE_EXPIRED"

    def test_inactive_plan(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session, license_key="AVS-INP-0001", is_active=False)
        response = api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-INP-0001",
                "device_fingerprint": "fp-inp",
            },
        )
        assert response.status_code == 403
        assert response.json()["detail"]["error_code"] == "PLAN_INACTIVE"

    def test_lifetime_plan_no_expiry(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(
            db_session,
            license_key="AVS-LIFE-0001",
            plan_name="Lifetime",
            duration_days=None,
            max_devices=3,
        )
        response = api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-LIFE-0001",
                "device_fingerprint": "fp-life",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["expiry"] is None
        assert body["grace_expiry"] is None
        assert body["edition"] == "Lifetime"
        assert body["remaining_devices"] == 2


# ── Validate ────────────────────────────────────────────────


class TestValidate:
    def test_validate_success(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session, license_key="AVS-VAL-0001")
        api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-VAL-0001",
                "device_fingerprint": "fp-val",
            },
        )
        response = api_client.post(
            "/api/licenses/validate",
            json={
                "license_key": "AVS-VAL-0001",
                "device_fingerprint": "fp-val",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["valid"] is True
        assert body["edition"] == "Monthly"
        assert body["status"] == "active"

    def test_validate_wrong_device(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session, license_key="AVS-VAL-0002")
        api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-VAL-0002",
                "device_fingerprint": "fp-val-2",
            },
        )
        response = api_client.post(
            "/api/licenses/validate",
            json={
                "license_key": "AVS-VAL-0002",
                "device_fingerprint": "fp-wrong",
            },
        )
        assert response.status_code == 403
        assert response.json()["detail"]["error_code"] == "WRONG_DEVICE"

    def test_validate_invalid_key(self, api_client: TestClient) -> None:
        response = api_client.post(
            "/api/licenses/validate",
            json={
                "license_key": "AVS-NOPE-0000",
                "device_fingerprint": "fp-any",
            },
        )
        assert response.status_code == 404
        assert response.json()["detail"]["error_code"] == "LICENSE_NOT_FOUND"

    def test_validate_revoked(self, db_session: Session, api_client: TestClient) -> None:
        _, _, lic = _seed_license(db_session, license_key="AVS-VAL-REV2", status="revoked")
        device = Device(
            license_id=lic.id,
            device_fingerprint="fp-val-rev",
            status="active",
        )
        db_session.add(device)
        db_session.commit()

        response = api_client.post(
            "/api/licenses/validate",
            json={
                "license_key": "AVS-VAL-REV2",
                "device_fingerprint": "fp-val-rev",
            },
        )
        assert response.status_code == 403
        assert response.json()["detail"]["error_code"] == "LICENSE_REVOKED"


# ── Deactivate ──────────────────────────────────────────────


class TestDeactivate:
    def test_deactivate_success(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session, license_key="AVS-DEACT-001")
        api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-DEACT-001",
                "device_fingerprint": "fp-deact",
            },
        )
        response = api_client.post(
            "/api/licenses/deactivate",
            json={
                "license_key": "AVS-DEACT-001",
                "device_fingerprint": "fp-deact",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert "deactivated" in body["message"].lower()

    def test_deactivate_only_one_device(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session, license_key="AVS-DEACT-002", max_devices=3)
        for fp in ("fp-a", "fp-b"):
            api_client.post(
                "/api/licenses/activate",
                json={
                    "email": "user@example.com",
                    "license_key": "AVS-DEACT-002",
                    "device_fingerprint": fp,
                },
            )
        api_client.post(
            "/api/licenses/deactivate",
            json={
                "license_key": "AVS-DEACT-002",
                "device_fingerprint": "fp-a",
            },
        )
        response = api_client.post(
            "/api/licenses/validate",
            json={
                "license_key": "AVS-DEACT-002",
                "device_fingerprint": "fp-b",
            },
        )
        assert response.status_code == 200
        assert response.json()["valid"] is True

    def test_deactivate_device_not_found(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session, license_key="AVS-DEACT-003")
        response = api_client.post(
            "/api/licenses/deactivate",
            json={
                "license_key": "AVS-DEACT-003",
                "device_fingerprint": "fp-nonexistent",
            },
        )
        assert response.status_code == 404
        assert response.json()["detail"]["error_code"] == "DEVICE_NOT_FOUND"


# ── Refresh ─────────────────────────────────────────────────


class TestRefresh:
    def test_refresh_success(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session, license_key="AVS-REF-001", max_devices=3)
        api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-REF-001",
                "device_fingerprint": "fp-ref",
            },
        )
        response = api_client.post(
            "/api/licenses/refresh",
            json={
                "license_key": "AVS-REF-001",
                "device_fingerprint": "fp-ref",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["license_status"] == "active"
        assert body["edition"] == "Monthly"
        assert body["max_devices"] == 3
        assert body["active_devices"] == 1
        assert body["remaining_devices"] == 2

    def test_refresh_wrong_device(self, db_session: Session, api_client: TestClient) -> None:
        _seed_license(db_session, license_key="AVS-REF-002")
        api_client.post(
            "/api/licenses/activate",
            json={
                "email": "user@example.com",
                "license_key": "AVS-REF-002",
                "device_fingerprint": "fp-ref-2",
            },
        )
        response = api_client.post(
            "/api/licenses/refresh",
            json={
                "license_key": "AVS-REF-002",
                "device_fingerprint": "fp-wrong",
            },
        )
        assert response.status_code == 403
        assert response.json()["detail"]["error_code"] == "WRONG_DEVICE"

    def test_refresh_invalid_key(self, api_client: TestClient) -> None:
        response = api_client.post(
            "/api/licenses/refresh",
            json={
                "license_key": "AVS-NOPE-REF",
                "device_fingerprint": "fp-any",
            },
        )
        assert response.status_code == 404


# ── Swagger / OpenAPI ───────────────────────────────────────


class TestSwagger:
    def test_openapi_contains_license_endpoints(self, api_client: TestClient) -> None:
        response = api_client.get("/openapi.json")
        assert response.status_code == 200
        paths = response.json()["paths"]
        assert "/api/licenses/activate" in paths
        assert "/api/licenses/validate" in paths
        assert "/api/licenses/deactivate" in paths
        assert "/api/licenses/refresh" in paths

    def test_openapi_has_request_response_schemas(self, api_client: TestClient) -> None:
        response = api_client.get("/openapi.json")
        assert response.status_code == 200
        components = response.json()["components"]["schemas"]
        assert "ActivateRequest" in components
        assert "ActivateResponse" in components
        assert "ValidateRequest" in components
        assert "ValidateResponse" in components
        assert "DeactivateRequest" in components
        assert "DeactivateResponse" in components
        assert "RefreshRequest" in components
        assert "RefreshResponse" in components

    def test_swagger_ui_accessible(self, api_client: TestClient) -> None:
        response = api_client.get("/docs")
        assert response.status_code == 200
