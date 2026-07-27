"""Tests for License Issuance Service (Milestone 4.0).

Covers:
- Migration (table exists with correct columns and indexes)
- Issue first license
- Repeated issue returns same license
- No entitlement (404/400)
- Cancelled entitlement
- Expired entitlement
- Suspended entitlement
- Duplicate prevention
- Signature generation and verification
- License key uniqueness
- Admin revoke
- Admin reissue
- Admin filtering
- Migration
- Customer API
- Admin API
- Concurrency (idempotent issuance)
- Unauthorized access
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models.customer_account import AccountStatus, CustomerAccount
from app.models.customer_entitlement import (
    ActivationType,
    CustomerEntitlement,
    Edition,
    EntitlementSource,
    EntitlementStatus,
)
from app.models.entitlement_license import EntitlementLicense, LicenseStatus
from app.models.product import Product


# ── Helpers ───────────────────────────────────────────────────


VALID_PASSWORD = "SecurePass123"
VALID_EMAIL = "license@example.com"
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


def _setup_customer(client: TestClient, email: str = VALID_EMAIL, phone: str = VALID_PHONE) -> str:
    _register(client, email=email, phone=phone)
    login = _login(client, email=email)
    token = login.json()["access_token"]
    import jwt
    cid = jwt.decode(token, options={"verify_signature": False})["sub"]
    return token, cid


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


def _seed_entitlement(
    session: Session,
    customer_id: str,
    product_id: int,
    **kwargs,
) -> CustomerEntitlement:
    defaults = dict(
        customer_id=customer_id,
        product_id=product_id,
        edition=Edition.FREE.value,
        status=EntitlementStatus.ACTIVE.value,
        source=EntitlementSource.AUTO_FREE.value,
        activation_type=ActivationType.LIFETIME.value,
        valid_from=datetime.now(timezone.utc),
        valid_until=None,
        auto_renew=False,
    )
    defaults.update(kwargs)
    e = CustomerEntitlement(**defaults)
    session.add(e)
    session.flush()
    return e


def _seed_license(
    session: Session,
    customer_id: str,
    entitlement_id: int,
    product_id: int,
    **kwargs,
) -> EntitlementLicense:
    defaults = dict(
        uuid=f"lic-uuid-{entitlement_id}",
        license_key=f"AVS-TEST-{entitlement_id:04d}",
        customer_id=customer_id,
        entitlement_id=entitlement_id,
        product_id=product_id,
        edition=Edition.FREE.value,
        status=LicenseStatus.ACTIVE.value,
        activation_type=ActivationType.LIFETIME.value,
        issued_at=datetime.now(timezone.utc),
        expires_at=None,
        last_refreshed_at=datetime.now(timezone.utc),
        signature="test-signature",
        public_metadata={},
        private_metadata={},
    )
    defaults.update(kwargs)
    lic = EntitlementLicense(**defaults)
    session.add(lic)
    session.flush()
    return lic


def _login_admin(client: TestClient) -> None:
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=False,
    )


# ── Migration Tests ───────────────────────────────────────────


class TestMigration:
    """Verify the entitlement_licenses table was created correctly."""

    def test_table_exists(self, db_session: Session):
        inspector = inspect(db_session.bind)
        assert "entitlement_licenses" in inspector.get_table_names()

    def test_columns_exist(self, db_session: Session):
        inspector = inspect(db_session.bind)
        columns = {c["name"] for c in inspector.get_columns("entitlement_licenses")}
        expected = {
            "id", "uuid", "license_key", "customer_id", "entitlement_id",
            "product_id", "edition", "status", "activation_type",
            "issued_at", "expires_at", "last_refreshed_at", "signature",
            "public_metadata", "private_metadata", "created_at", "updated_at",
        }
        assert expected.issubset(columns), f"Missing columns: {expected - columns}"

    def test_indexes_exist(self, db_session: Session):
        inspector = inspect(db_session.bind)
        indexes = {i["name"] for i in inspector.get_indexes("entitlement_licenses")}
        expected = {
            "ix_entitlement_licenses_uuid",
            "ix_entitlement_licenses_license_key",
            "ix_entitlement_licenses_customer_id",
            "ix_entitlement_licenses_entitlement_id",
            "ix_entitlement_licenses_product_id",
            "ix_entitlement_licenses_edition",
            "ix_entitlement_licenses_status",
            "ix_entitlement_licenses_entitlement_active",
        }
        assert expected.issubset(indexes), f"Missing indexes: {expected - indexes}"


# ── Customer License Issuance Tests ───────────────────────────


class TestIssueLicense:
    """POST /api/customer/products/{code}/license"""

    def test_issue_first_license(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="issue1@example.com", phone="+1111111111")

        # Create entitlement
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["issued"] is True
        lic = data["license"]
        assert lic["uuid"] is not None
        assert lic["license_key"].startswith("AVS-")
        assert lic["edition"] == "FREE"
        assert lic["status"] == "ACTIVE"
        assert lic["signature"] is not None
        assert len(lic["signature"]) > 0
        assert lic["issued_at"] is not None

    def test_repeated_issue_returns_same(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="issue2@example.com", phone="+2222222222")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()

        r1 = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert r1.status_code == 200
        assert r1.json()["issued"] is True
        uuid1 = r1.json()["license"]["uuid"]

        r2 = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert r2.status_code == 200
        assert r2.json()["issued"] is False
        uuid2 = r2.json()["license"]["uuid"]
        assert uuid1 == uuid2

    def test_no_entitlement(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        token, _ = _setup_customer(api_client, email="noent@example.com", phone="+3333333333")

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 400
        assert "ACTIVE entitlement" in resp.json()["detail"]

    def test_product_not_found(self, api_client: TestClient, db_session: Session):
        token, _ = _setup_customer(api_client, email="noprod@example.com", phone="+4444444444")
        resp = api_client.post(
            "/api/customer/products/nonexistent/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 404

    def test_cancelled_entitlement(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="cancel@example.com", phone="+5555555555")
        _seed_entitlement(
            db_session, cid, product.id,
            status=EntitlementStatus.CANCELLED.value,
        )
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 400

    def test_expired_entitlement(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="expired@example.com", phone="+6666666666")
        _seed_entitlement(
            db_session, cid, product.id,
            status=EntitlementStatus.EXPIRED.value,
        )
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 400

    def test_suspended_entitlement(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="suspend@example.com", phone="+7777777777")
        _seed_entitlement(
            db_session, cid, product.id,
            status=EntitlementStatus.SUSPENDED.value,
        )
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 400

    def test_unauthorized(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
        )
        assert resp.status_code == 401


# ── Signature Tests ───────────────────────────────────────────


class TestSignature:
    """Verify license signatures are generated and verifiable."""

    def test_signature_generated(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="sig1@example.com", phone="+8888888888")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        sig = resp.json()["license"]["signature"]
        assert sig is not None
        assert len(sig) > 50  # Base64-encoded RSA signature is substantial

    def test_signature_verifies(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="sig2@example.com", phone="+9999999999")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        lic_data = resp.json()["license"]

        # Retrieve the license from DB to get the full payload
        from sqlalchemy import select
        lic = db_session.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.uuid == lic_data["uuid"]
            )
        ).scalar_one()

        # Verify signature
        from app.customer.license_signer import LicenseSigner
        from app.customer.license_service import _build_license_payload

        signer = LicenseSigner()
        payload = _build_license_payload(lic)
        assert signer.verify(payload, lic.signature) is True

    def test_signature_tamper_detected(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="sig3@example.com", phone="+1010101010")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        lic_data = resp.json()["license"]

        from sqlalchemy import select
        lic = db_session.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.uuid == lic_data["uuid"]
            )
        ).scalar_one()

        from app.customer.license_signer import LicenseSigner
        from app.customer.license_service import _build_license_payload

        signer = LicenseSigner()
        # Tamper with the payload
        payload = _build_license_payload(lic)
        payload["edition"] = "HACKED"
        assert signer.verify(payload, lic.signature) is False


# ── License Key Uniqueness ────────────────────────────────────


class TestLicenseKeyUniqueness:
    """Verify license keys are unique."""

    def test_key_format(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="key1@example.com", phone="+1212121212")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        key = resp.json()["license"]["license_key"]
        # Format: AVS-XXXX-XXXX-XXXX-XXXX
        parts = key.split("-")
        assert parts[0] == "AVS"
        assert len(parts) == 5
        for part in parts[1:]:
            assert len(part) == 4

    def test_multiple_customers_unique_keys(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        keys = set()
        for i in range(5):
            email = f"multi{i}@example.com"
            phone = f"+200000000{i}"
            token, cid = _setup_customer(api_client, email=email, phone=phone)
            _seed_entitlement(db_session, cid, product.id)
            db_session.commit()

            resp = api_client.post(
                "/api/customer/products/optimizer/license",
                headers=_auth_header(token),
            )
            assert resp.status_code == 200
            keys.add(resp.json()["license"]["license_key"])

        assert len(keys) == 5  # All unique


# ── Duplicate Prevention ──────────────────────────────────────


class TestDuplicatePrevention:
    """Verify no duplicate ACTIVE licenses for an entitlement."""

    def test_one_active_license_per_entitlement(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="dup1@example.com", phone="+3030303030")
        ent = _seed_entitlement(db_session, cid, product.id)
        db_session.commit()

        # Issue license
        r1 = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert r1.status_code == 200
        assert r1.json()["issued"] is True

        # Issue again — should return same
        r2 = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert r2.status_code == 200
        assert r2.json()["issued"] is False
        assert r1.json()["license"]["uuid"] == r2.json()["license"]["uuid"]

        # Verify only one license in DB
        from sqlalchemy import select
        count = db_session.execute(
            select(EntitlementLicense).where(
                EntitlementLicense.entitlement_id == ent.id,
                EntitlementLicense.status == LicenseStatus.ACTIVE.value,
            )
        ).scalars().all()
        assert len(count) == 1


# ── Admin API Tests ───────────────────────────────────────────


class TestAdminListLicenses:
    """GET /admin/api/e-licenses"""

    def test_list_licenses(self, api_client: TestClient, db_session: Session):
        _login_admin(api_client)
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="admin1@example.com", phone="+4040404040")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()

        # Issue a license via customer API
        api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )

        resp = api_client.get("/admin/api/e-licenses")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 1
        assert len(data["items"]) >= 1

    def test_list_filter_by_customer(self, api_client: TestClient, db_session: Session):
        _login_admin(api_client)
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="filter1@example.com", phone="+5050505050")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()
        api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )

        resp = api_client.get(f"/admin/api/e-licenses?customer_id={cid}")
        assert resp.status_code == 200
        data = resp.json()
        assert all(item["customer_id"] == cid for item in data["items"])

    def test_list_filter_by_edition(self, api_client: TestClient, db_session: Session):
        _login_admin(api_client)
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="filter2@example.com", phone="+6060606060")
        _seed_entitlement(db_session, cid, product.id, edition=Edition.FREE.value)
        db_session.commit()
        api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )

        resp = api_client.get("/admin/api/e-licenses?edition=FREE")
        assert resp.status_code == 200
        data = resp.json()
        assert all(item["edition"] == "FREE" for item in data["items"])

    def test_list_filter_by_status(self, api_client: TestClient, db_session: Session):
        _login_admin(api_client)
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="filter3@example.com", phone="+7070707070")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()
        api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )

        resp = api_client.get("/admin/api/e-licenses?license_status=ACTIVE")
        assert resp.status_code == 200
        data = resp.json()
        assert all(item["status"] == "ACTIVE" for item in data["items"])

    def test_list_unauthorized(self, api_client: TestClient):
        resp = api_client.get("/admin/api/e-licenses")
        assert resp.status_code == 401


class TestAdminGetLicense:
    """GET /admin/api/e-licenses/{id}"""

    def test_get_license(self, api_client: TestClient, db_session: Session):
        _login_admin(api_client)
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="get1@example.com", phone="+8080808080")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()
        api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )

        # Get list first
        resp = api_client.get("/admin/api/e-licenses")
        license_id = resp.json()["items"][0]["id"]

        resp2 = api_client.get(f"/admin/api/e-licenses/{license_id}")
        assert resp2.status_code == 200
        data = resp2.json()
        assert data["id"] == license_id
        assert data["license_key"].startswith("AVS-")
        assert data["product_code"] == "optimizer"
        assert data["private_metadata"] is not None

    def test_get_license_not_found(self, api_client: TestClient):
        _login_admin(api_client)
        resp = api_client.get("/admin/api/e-licenses/99999")
        assert resp.status_code == 404

    def test_get_license_unauthorized(self, api_client: TestClient):
        resp = api_client.get("/admin/api/e-licenses/1")
        assert resp.status_code == 401


class TestAdminRevoke:
    """POST /admin/api/e-licenses/revoke"""

    def test_revoke_license(self, api_client: TestClient, db_session: Session):
        _login_admin(api_client)
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="revoke1@example.com", phone="+9090909090")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()
        api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )

        resp = api_client.get("/admin/api/e-licenses")
        license_id = resp.json()["items"][0]["id"]

        resp2 = api_client.post(
            "/admin/api/e-licenses/revoke",
            json={"license_id": license_id},
        )
        assert resp2.status_code == 200
        data = resp2.json()
        assert data["status"] == "REVOKED"

        # Verify customer can no longer get the same license
        resp3 = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp3.status_code == 200
        assert resp3.json()["issued"] is True  # New license issued
        assert resp3.json()["license"]["uuid"] != data["uuid"]

    def test_revoke_not_found(self, api_client: TestClient):
        _login_admin(api_client)
        resp = api_client.post(
            "/admin/api/e-licenses/revoke",
            json={"license_id": 99999},
        )
        assert resp.status_code == 404

    def test_revoke_unauthorized(self, api_client: TestClient):
        resp = api_client.post(
            "/admin/api/e-licenses/revoke",
            json={"license_id": 1},
        )
        assert resp.status_code == 401


class TestAdminReissue:
    """POST /admin/api/e-licenses/reissue"""

    def test_reissue_license(self, api_client: TestClient, db_session: Session):
        _login_admin(api_client)
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="reissue1@example.com", phone="+1112223334")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()
        api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )

        resp = api_client.get("/admin/api/e-licenses")
        old_license = resp.json()["items"][0]
        old_id = old_license["id"]
        old_key = old_license["license_key"]

        resp2 = api_client.post(
            "/admin/api/e-licenses/reissue",
            json={"license_id": old_id},
        )
        assert resp2.status_code == 200
        new_data = resp2.json()
        assert new_data["status"] == "ACTIVE"
        assert new_data["license_key"] != old_key
        assert new_data["uuid"] != old_license["uuid"]

        # Verify old license is revoked
        resp3 = api_client.get(f"/admin/api/e-licenses/{old_id}")
        assert resp3.json()["status"] == "REVOKED"

    def test_reissue_not_found(self, api_client: TestClient):
        _login_admin(api_client)
        resp = api_client.post(
            "/admin/api/e-licenses/reissue",
            json={"license_id": 99999},
        )
        assert resp.status_code == 404

    def test_reissue_unauthorized(self, api_client: TestClient):
        resp = api_client.post(
            "/admin/api/e-licenses/reissue",
            json={"license_id": 1},
        )
        assert resp.status_code == 401


# ── Concurrency / Idempotency Tests ───────────────────────────


class TestConcurrency:
    """Verify idempotent issuance under repeated calls."""

    def test_concurrent_issue_same_result(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="conc1@example.com", phone="+2223334445")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()

        # Issue multiple times rapidly
        uuids = set()
        for _ in range(5):
            resp = api_client.post(
                "/api/customer/products/optimizer/license",
                headers=_auth_header(token),
            )
            assert resp.status_code == 200
            uuids.add(resp.json()["license"]["uuid"])

        # All calls should return the same license
        assert len(uuids) == 1


# ── License Lifecycle Tests ───────────────────────────────────


class TestLicenseLifecycle:
    """Verify license state transitions."""

    def test_revoke_then_reissue_new_key(self, api_client: TestClient, db_session: Session):
        _login_admin(api_client)
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="life1@example.com", phone="+3334445556")
        _seed_entitlement(db_session, cid, product.id)
        db_session.commit()

        # Issue
        r1 = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        key1 = r1.json()["license"]["license_key"]

        # Revoke
        resp = api_client.get("/admin/api/e-licenses")
        license_id = resp.json()["items"][0]["id"]
        api_client.post(
            "/admin/api/e-licenses/revoke",
            json={"license_id": license_id},
        )

        # Issue again — should get new license
        r2 = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert r2.json()["issued"] is True
        key2 = r2.json()["license"]["license_key"]
        assert key1 != key2

    def test_expired_entitlement_no_license(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="life2@example.com", phone="+4445556667")
        # Create entitlement that's already expired
        _seed_entitlement(
            db_session, cid, product.id,
            status=EntitlementStatus.EXPIRED.value,
            valid_until=datetime.now(timezone.utc) - timedelta(days=1),
        )
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 400


# ══════════════════════════════════════════════════════════════════════════════
# License Redemption — POST /api/customer/licenses/redeem
# ══════════════════════════════════════════════════════════════════════════════


class TestLicenseRedeem:
    """POST /api/customer/licenses/redeem — redeem a license key."""

    def test_redeem_own_license(self, api_client: TestClient, db_session: Session):
        """Customer redeems a license that already belongs to them — returns redeemed=False."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="redeem_own@example.com", phone="+1000000201")
        _seed_entitlement(db_session, cid, product.id, edition=Edition.PROFESSIONAL.value)
        db_session.commit()

        # Issue a license first
        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        key = resp.json()["license"]["license_key"]

        # Redeem the same key
        resp = api_client.post(
            "/api/customer/licenses/redeem",
            json={"license_key": key},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["redeemed"] is False
        assert data["license"]["license_key"] == key

    def test_redeem_other_customer_license(self, api_client: TestClient, db_session: Session):
        """Customer redeems a license belonging to another customer — gets reassigned."""
        product = _seed_product(db_session)
        db_session.commit()

        # Customer 1 gets a license
        token1, cid1 = _setup_customer(api_client, email="redeem_src@example.com", phone="+1000000202")
        _seed_entitlement(db_session, cid1, product.id, edition=Edition.PROFESSIONAL.value)
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token1),
        )
        assert resp.status_code == 200
        key = resp.json()["license"]["license_key"]

        # Customer 2 redeems the same key
        token2, cid2 = _setup_customer(api_client, email="redeem_dst@example.com", phone="+1000000203")
        resp = api_client.post(
            "/api/customer/licenses/redeem",
            json={"license_key": key},
            headers=_auth_header(token2),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["redeemed"] is True
        assert data["license"]["license_key"] == key

        # Customer 2 can now access the license
        resp = api_client.get(
            "/api/customer/license/current",
            headers=_auth_header(token2),
        )
        assert resp.status_code == 200
        assert resp.json()["license"] is not None
        assert resp.json()["license"]["license_key"] == key

    def test_redeem_not_found(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        token, _ = _setup_customer(api_client, email="redeem_nf@example.com", phone="+1000000204")
        resp = api_client.post(
            "/api/customer/licenses/redeem",
            json={"license_key": "AVS-NOPE-0000-0000-0000"},
            headers=_auth_header(token),
        )
        assert resp.status_code == 400
        assert "not found" in resp.json()["detail"].lower()

    def test_redeem_revoked_license(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="redeem_rev@example.com", phone="+1000000205")
        _seed_entitlement(db_session, cid, product.id, edition=Edition.PROFESSIONAL.value)
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        key = resp.json()["license"]["license_key"]

        # Revoke via admin
        _login_admin(api_client)
        lic = db_session.query(EntitlementLicense).filter_by(license_key=key).one()
        fd = {"status": "REVOKED"}
        api_client.put(f"/admin/api/licenses/{lic.id}/status", data=fd)

        # Try to redeem revoked license
        resp = api_client.post(
            "/api/customer/licenses/redeem",
            json={"license_key": key},
            headers=_auth_header(token),
        )
        assert resp.status_code == 400
        assert "ACTIVE" in resp.json()["detail"]

    def test_redeem_unauthenticated(self, api_client: TestClient, db_session: Session):
        resp = api_client.post(
            "/api/customer/licenses/redeem",
            json={"license_key": "AVS-TEST-0001"},
        )
        assert resp.status_code == 401

    def test_redeem_case_insensitive(self, api_client: TestClient, db_session: Session):
        """License key lookup should be case-insensitive."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="redeem_ci@example.com", phone="+1000000206")
        _seed_entitlement(db_session, cid, product.id, edition=Edition.PROFESSIONAL.value)
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        key = resp.json()["license"]["license_key"]

        # Redeem with lowercase
        resp = api_client.post(
            "/api/customer/licenses/redeem",
            json={"license_key": key.lower()},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        assert resp.json()["license"]["license_key"] == key

    def test_redeem_with_whitespace(self, api_client: TestClient, db_session: Session):
        """License key with surrounding whitespace should be stripped."""
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="redeem_ws@example.com", phone="+1000000207")
        _seed_entitlement(db_session, cid, product.id, edition=Edition.PROFESSIONAL.value)
        db_session.commit()

        resp = api_client.post(
            "/api/customer/products/optimizer/license",
            headers=_auth_header(token),
        )
        key = resp.json()["license"]["license_key"]

        resp = api_client.post(
            "/api/customer/licenses/redeem",
            json={"license_key": f"  {key}  "},
            headers=_auth_header(token),
        )
        assert resp.status_code == 200
        assert resp.json()["license"]["license_key"] == key


# ══════════════════════════════════════════════════════════════════════════════
# Admin License Generation — POST /admin/api/licenses/generate
# ══════════════════════════════════════════════════════════════════════════════


class TestAdminGenerateLicense:
    """POST /admin/api/licenses/generate — admin generates a license for a customer."""

    def test_generate_license_for_customer(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="gen_lic@example.com", phone="+1000000301")

        _login_admin(api_client)
        resp = api_client.post(
            "/admin/api/licenses/generate",
            data={
                "customer_id": cid,
                "product_id": str(product.id),
                "edition": "PROFESSIONAL",
                "activation_type": "LIFETIME",
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["success"] is True
        assert data["license"] is not None
        assert data["license"]["license_key"].startswith("AVS-")
        assert data["issued"] is True

    def test_generate_license_with_duration(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="gen_dur@example.com", phone="+1000000302")

        _login_admin(api_client)
        resp = api_client.post(
            "/admin/api/licenses/generate",
            data={
                "customer_id": cid,
                "product_id": str(product.id),
                "edition": "PROFESSIONAL",
                "activation_type": "SUBSCRIPTION",
                "duration_days": "365",
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["success"] is True
        assert data["license"]["expires_at"] is not None

    def test_generate_license_bad_customer(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        _login_admin(api_client)
        resp = api_client.post(
            "/admin/api/licenses/generate",
            data={
                "customer_id": "nonexistent-id",
                "product_id": str(product.id),
            },
        )
        assert resp.status_code == 400

    def test_generate_license_bad_product(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="gen_bp@example.com", phone="+1000000303")

        _login_admin(api_client)
        resp = api_client.post(
            "/admin/api/licenses/generate",
            data={
                "customer_id": cid,
                "product_id": "99999",
            },
        )
        assert resp.status_code == 400

    def test_generate_license_unauthenticated(self, api_client: TestClient, db_session: Session):
        product = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="gen_noauth@example.com", phone="+1000000304")

        resp = api_client.post(
            "/admin/api/licenses/generate",
            data={
                "customer_id": cid,
                "product_id": str(product.id),
            },
        )
        assert resp.status_code == 401

    def test_generate_then_redeem_workflow(self, api_client: TestClient, db_session: Session):
        """Full workflow: admin generates license -> customer redeems it."""
        product = _seed_product(db_session)
        db_session.commit()

        # Admin generates a license for customer 1
        token1, cid1 = _setup_customer(api_client, email="wf1@example.com", phone="+1000000305")
        _login_admin(api_client)
        resp = api_client.post(
            "/admin/api/licenses/generate",
            data={
                "customer_id": cid1,
                "product_id": str(product.id),
                "edition": "PROFESSIONAL",
                "activation_type": "LIFETIME",
            },
        )
        assert resp.status_code == 201
        key = resp.json()["license"]["license_key"]

        # Customer 2 redeems the key
        token2, cid2 = _setup_customer(api_client, email="wf2@example.com", phone="+1000000306")
        resp = api_client.post(
            "/api/customer/licenses/redeem",
            json={"license_key": key},
            headers=_auth_header(token2),
        )
        assert resp.status_code == 200
        assert resp.json()["redeemed"] is True

        # Customer 2 can now use the license
        resp = api_client.get(
            "/api/customer/license/current",
            headers=_auth_header(token2),
        )
        assert resp.status_code == 200
        assert resp.json()["license"]["license_key"] == key
