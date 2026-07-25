"""Tests for Automatic Free Product Entitlement provisioning.

Covers:
- First provisioning (creates FREE entitlement)
- Repeated provisioning (idempotent — returns existing)
- Customer already owns FREE (returns existing)
- Customer owns PROFESSIONAL (returns paid, no FREE created)
- Customer owns ULTIMATE (returns paid, no FREE created)
- Cancelled entitlement (creates new FREE)
- Expired entitlement (creates new FREE)
- Unauthorized request (401)
- Dashboard reflects ownership after provisioning
- Product not found (404)
- Inactive product (400)
- Concurrency protection (no duplicates)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.customer_entitlement import (
    ActivationType,
    CustomerEntitlement,
    Edition,
    EntitlementSource,
    EntitlementStatus,
)
from app.models.product import Product


# ── Helpers ───────────────────────────────────────────────────

VALID_PASSWORD = "SecurePass123"
VALID_EMAIL = "prov@example.com"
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
    """Register + login, return (token, customer_id)."""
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


def _seed_entitlement(session: Session, customer_id: str, product_id: int, **kwargs) -> CustomerEntitlement:
    defaults = dict(
        customer_id=customer_id,
        product_id=product_id,
        edition=Edition.FREE.value,
        status=EntitlementStatus.ACTIVE.value,
        source=EntitlementSource.AUTO_FREE.value,
        activation_type=ActivationType.LIFETIME.value,
        auto_renew=False,
    )
    defaults.update(kwargs)
    e = CustomerEntitlement(**defaults)
    session.add(e)
    session.flush()
    return e


# ── Tests ─────────────────────────────────────────────────────


class TestFirstProvisioning:
    """First-time provisioning creates a FREE entitlement."""

    def test_first_provisioning_creates_free(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        token, _ = _setup_customer(api_client)

        r = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["created"] is True
        ent = data["entitlement"]
        assert ent["product_code"] == "optimizer"
        assert ent["edition"] == "FREE"
        assert ent["status"] == "ACTIVE"
        assert ent["activation_type"] == "LIFETIME"
        assert ent["valid_until"] is None
        assert ent["auto_renew"] is False
        assert ent["uuid"] is not None

    def test_first_provisioning_creates_entitlement_in_db(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="dbcheck@example.com")

        api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )

        # Verify it's in the database
        from sqlalchemy import select

        ent = db_session.execute(
            select(CustomerEntitlement).where(
                CustomerEntitlement.customer_id == cid,
                CustomerEntitlement.product_id == p.id,
            )
        ).scalar_one_or_none()
        assert ent is not None
        assert ent.edition == Edition.FREE.value
        assert ent.status == EntitlementStatus.ACTIVE.value
        assert ent.source == EntitlementSource.AUTO_FREE.value


class TestRepeatedProvisioning:
    """Repeated provisioning is idempotent."""

    def test_repeated_provisioning_returns_same(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        token, _ = _setup_customer(api_client, email="repeat@example.com")

        r1 = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )
        assert r1.status_code == 200
        assert r1.json()["created"] is True
        uuid1 = r1.json()["entitlement"]["uuid"]

        r2 = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )
        assert r2.status_code == 200
        assert r2.json()["created"] is False
        uuid2 = r2.json()["entitlement"]["uuid"]

        assert uuid1 == uuid2

    def test_repeated_provisioning_no_duplicate_in_db(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="nodup@example.com")

        for _ in range(5):
            api_client.post(
                "/api/customer/products/optimizer/provision",
                headers=_auth_header(token),
            )

        from sqlalchemy import select, func

        count = db_session.execute(
            select(func.count()).select_from(CustomerEntitlement).where(
                CustomerEntitlement.customer_id == cid,
                CustomerEntitlement.product_id == p.id,
            )
        ).scalar()
        assert count == 1


class TestProvisioningWithPaidEntitlement:
    """If customer has a paid entitlement, provisioning returns it without creating FREE."""

    def test_professional_entitlement_returned(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="prof@example.com")

        # Create a PROFESSIONAL entitlement directly
        _seed_entitlement(
            db_session, customer_id=cid, product_id=p.id,
            edition=Edition.PROFESSIONAL.value,
            source=EntitlementSource.PURCHASE.value,
        )
        db_session.commit()

        r = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["created"] is False
        assert data["entitlement"]["edition"] == "PROFESSIONAL"

        # Verify no FREE entitlement was created
        from sqlalchemy import select, func

        count = db_session.execute(
            select(func.count()).select_from(CustomerEntitlement).where(
                CustomerEntitlement.customer_id == cid,
                CustomerEntitlement.product_id == p.id,
                CustomerEntitlement.edition == Edition.FREE.value,
            )
        ).scalar()
        assert count == 0

    def test_ultimate_entitlement_returned(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="ult@example.com", phone="+1777777777")

        _seed_entitlement(
            db_session, customer_id=cid, product_id=p.id,
            edition=Edition.ULTIMATE.value,
            source=EntitlementSource.PURCHASE.value,
        )
        db_session.commit()

        r = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["created"] is False
        assert data["entitlement"]["edition"] == "ULTIMATE"

    def test_total_security_entitlement_returned(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="ts@example.com", phone="+1666666666")

        _seed_entitlement(
            db_session, customer_id=cid, product_id=p.id,
            edition=Edition.TOTAL_SECURITY.value,
            source=EntitlementSource.PURCHASE.value,
        )
        db_session.commit()

        r = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["created"] is False
        assert data["entitlement"]["edition"] == "TOTAL_SECURITY"

    def test_cancelled_paid_entitlement_creates_free(self, api_client: TestClient, db_session: Session):
        """A cancelled paid entitlement should allow FREE provisioning."""
        p = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="cp@example.com", phone="+1555555555")

        _seed_entitlement(
            db_session, customer_id=cid, product_id=p.id,
            edition=Edition.PROFESSIONAL.value,
            status=EntitlementStatus.CANCELLED.value,
            source=EntitlementSource.PURCHASE.value,
        )
        db_session.commit()

        r = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["created"] is True
        assert data["entitlement"]["edition"] == "FREE"


class TestProvisioningWithCancelledExpired:
    """Cancelled or expired entitlements should not block FREE provisioning."""

    def test_cancelled_entitlement_creates_new_free(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="canc@example.com", phone="+1444444444")

        # Create a cancelled FREE entitlement
        _seed_entitlement(
            db_session, customer_id=cid, product_id=p.id,
            edition=Edition.FREE.value,
            status=EntitlementStatus.CANCELLED.value,
        )
        db_session.commit()

        r = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["created"] is True
        assert data["entitlement"]["status"] == "ACTIVE"
        assert data["entitlement"]["edition"] == "FREE"

        # Verify two entitlements exist (cancelled + new active)
        from sqlalchemy import select, func

        count = db_session.execute(
            select(func.count()).select_from(CustomerEntitlement).where(
                CustomerEntitlement.customer_id == cid,
                CustomerEntitlement.product_id == p.id,
            )
        ).scalar()
        assert count == 2

    def test_expired_entitlement_creates_new_free(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="exp@example.com", phone="+1333333333")

        # Create an expired FREE entitlement
        past = datetime.now(timezone.utc) - timedelta(days=30)
        _seed_entitlement(
            db_session, customer_id=cid, product_id=p.id,
            edition=Edition.FREE.value,
            status=EntitlementStatus.EXPIRED.value,
            valid_until=past,
        )
        db_session.commit()

        r = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["created"] is True
        assert data["entitlement"]["status"] == "ACTIVE"

    def test_cancelled_entitlement_not_reactivated(self, api_client: TestClient, db_session: Session):
        """The cancelled entitlement itself should not be reactivated."""
        p = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="noreact@example.com", phone="+1222222222")

        cancelled = _seed_entitlement(
            db_session, customer_id=cid, product_id=p.id,
            edition=Edition.FREE.value,
            status=EntitlementStatus.CANCELLED.value,
        )
        db_session.commit()
        cancelled_uuid = cancelled.uuid

        r = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )
        assert r.status_code == 200
        new_uuid = r.json()["entitlement"]["uuid"]
        assert new_uuid != cancelled_uuid


class TestProvisioningAuth:
    """Authentication tests."""

    def test_unauthorized_no_token(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        r = api_client.post("/api/customer/products/optimizer/provision")
        assert r.status_code == 401

    def test_unauthorized_invalid_token(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        r = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header("invalid.token.here"),
        )
        assert r.status_code == 401


class TestProvisioningErrors:
    """Error cases."""

    def test_product_not_found(self, api_client: TestClient):
        token, _ = _setup_customer(api_client, email="notfound@example.com", phone="+1999999999")

        r = api_client.post(
            "/api/customer/products/nonexistent/provision",
            headers=_auth_header(token),
        )
        assert r.status_code == 404

    def test_inactive_product(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session, status="retired")
        db_session.commit()

        token, _ = _setup_customer(api_client, email="inactive@example.com", phone="+1888888888")

        r = api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )
        assert r.status_code == 400


class TestDashboardReflectsOwnership:
    """Dashboard must show owned=True after provisioning."""

    def test_dashboard_owned_after_provisioning(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        token, _ = _setup_customer(api_client, email="dash@example.com", phone="+1111111111")

        # Before provisioning — owned should be False
        r_before = api_client.get(
            "/api/customer/dashboard",
            headers=_auth_header(token),
        )
        assert r_before.status_code == 200
        products_before = r_before.json()["products"]
        assert len(products_before) == 1
        assert products_before[0]["owned"] is False
        assert products_before[0]["edition"] is None

        # Provision
        api_client.post(
            "/api/customer/products/optimizer/provision",
            headers=_auth_header(token),
        )

        # After provisioning — owned should be True with FREE edition
        r_after = api_client.get(
            "/api/customer/dashboard",
            headers=_auth_header(token),
        )
        assert r_after.status_code == 200
        products_after = r_after.json()["products"]
        assert len(products_after) == 1
        assert products_after[0]["owned"] is True
        assert products_after[0]["edition"] == "FREE"

    def test_dashboard_owned_professional(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="dashprof@example.com", phone="+1000000001")

        # Create PROFESSIONAL entitlement directly
        _seed_entitlement(
            db_session, customer_id=cid, product_id=p.id,
            edition=Edition.PROFESSIONAL.value,
        )
        db_session.commit()

        r = api_client.get(
            "/api/customer/dashboard",
            headers=_auth_header(token),
        )
        assert r.status_code == 200
        products = r.json()["products"]
        assert products[0]["owned"] is True
        assert products[0]["edition"] == "PROFESSIONAL"


class TestConcurrencyProtection:
    """Ensure no duplicate entitlements even under rapid sequential calls."""

    def test_rapid_sequential_calls(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        token, cid = _setup_customer(api_client, email="concurrent@example.com", phone="+1000000002")

        # Fire 10 rapid requests
        results = []
        for _ in range(10):
            r = api_client.post(
                "/api/customer/products/optimizer/provision",
                headers=_auth_header(token),
            )
            results.append(r.json())

        # Only the first should be created=True
        created_count = sum(1 for r in results if r["created"])
        assert created_count == 1

        # All should return the same entitlement
        uuids = {r["entitlement"]["uuid"] for r in results}
        assert len(uuids) == 1

        # Verify only one entitlement in DB
        from sqlalchemy import select, func

        count = db_session.execute(
            select(func.count()).select_from(CustomerEntitlement).where(
                CustomerEntitlement.customer_id == cid,
                CustomerEntitlement.product_id == p.id,
            )
        ).scalar()
        assert count == 1
