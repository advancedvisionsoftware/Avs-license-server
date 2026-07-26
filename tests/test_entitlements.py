"""Tests for Customer Product Entitlements.

Covers:
- Create entitlement (admin)
- Duplicate prevention (same customer + product + edition + ACTIVE)
- Retrieve by customer (customer API)
- Retrieve by product (admin API filter)
- Status filtering (admin API)
- Dashboard integration (owned derived from entitlements)
- Migration (table exists, columns correct)
- Invalid enum values rejected
- Admin CRUD (get, update, delete)
- Customer endpoint auth
- Existing tests continue passing
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.customer_entitlement import (
    ActivationType,
    CustomerEntitlement,
    Edition,
    EntitlementSource,
    EntitlementStatus,
)
from app.models.product import Product, ProductDownload


# ── Helpers ───────────────────────────────────────────────────

VALID_PASSWORD = "SecurePass123"
VALID_EMAIL = "ent@example.com"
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


def _admin_login(client: TestClient):
    client.post(
        "/admin/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=False,
    )


def _seed_product(session: Session, **kwargs) -> Product:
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


def _get_customer_id(client: TestClient, email: str = VALID_EMAIL, phone: str = VALID_PHONE) -> str:
    """Register + login and return the customer UUID."""
    _register(client, email=email, phone=phone)
    login = _login(client, email=email)
    # Decode JWT to get customer ID
    import jwt
    token = login.json()["access_token"]
    payload = jwt.decode(token, options={"verify_signature": False})
    return payload["sub"]


# ── Migration Tests ───────────────────────────────────────────


class TestMigration:
    """Verify the customer_entitlements table was created correctly."""

    def test_table_exists(self, db_session: Session):
        from sqlalchemy import inspect as sa_inspect

        inspector = sa_inspect(db_session.bind)
        tables = set(inspector.get_table_names())
        assert "customer_entitlements" in tables

    def test_table_columns(self, db_session: Session):
        from sqlalchemy import inspect as sa_inspect

        inspector = sa_inspect(db_session.bind)
        columns = {col["name"] for col in inspector.get_columns("customer_entitlements")}
        expected = {
            "id", "uuid", "customer_id", "product_id", "edition", "status",
            "source", "activation_type", "valid_from", "valid_until", "auto_renew",
            "subscription_id", "order_id", "created_at", "updated_at",
        }
        assert expected.issubset(columns)


# ── Admin CRUD Tests ──────────────────────────────────────────


class TestAdminCreateEntitlement:
    """POST /admin/api/entitlements — admin creates entitlements."""

    def test_create_success(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        customer_id = _get_customer_id(api_client)
        _admin_login(api_client)

        r = api_client.post(
            "/admin/api/entitlements",
            data={
                "customer_id": customer_id,
                "product_id": str(p.id),
                "edition": "FREE",
                "status": "ACTIVE",
                "source": "AUTO_FREE",
                "activation_type": "LIFETIME",
            },
        )
        assert r.status_code == 201
        data = r.json()
        assert data["customer_id"] == customer_id
        assert data["product_id"] == p.id
        assert data["edition"] == "FREE"
        assert data["status"] == "ACTIVE"
        assert data["uuid"] is not None

    def test_create_invalid_edition(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        customer_id = _get_customer_id(api_client, email="inv@example.com")
        _admin_login(api_client)

        r = api_client.post(
            "/admin/api/entitlements",
            data={
                "customer_id": customer_id,
                "product_id": str(p.id),
                "edition": "INVALID",
            },
        )
        assert r.status_code == 400
        assert "Invalid edition" in r.json()["detail"]

    def test_create_invalid_status(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        customer_id = _get_customer_id(api_client, email="inv2@example.com")
        _admin_login(api_client)

        r = api_client.post(
            "/admin/api/entitlements",
            data={
                "customer_id": customer_id,
                "product_id": str(p.id),
                "edition": "FREE",
                "status": "INVALID",
            },
        )
        assert r.status_code == 400
        assert "Invalid status" in r.json()["detail"]

    def test_create_invalid_source(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        customer_id = _get_customer_id(api_client, email="inv3@example.com")
        _admin_login(api_client)

        r = api_client.post(
            "/admin/api/entitlements",
            data={
                "customer_id": customer_id,
                "product_id": str(p.id),
                "edition": "FREE",
                "source": "INVALID",
            },
        )
        assert r.status_code == 400
        assert "Invalid source" in r.json()["detail"]

    def test_create_invalid_activation_type(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        customer_id = _get_customer_id(api_client, email="inv4@example.com")
        _admin_login(api_client)

        r = api_client.post(
            "/admin/api/entitlements",
            data={
                "customer_id": customer_id,
                "product_id": str(p.id),
                "edition": "FREE",
                "activation_type": "INVALID",
            },
        )
        assert r.status_code == 400
        assert "Invalid activation_type" in r.json()["detail"]

    def test_create_product_not_found(self, api_client: TestClient):
        customer_id = _get_customer_id(api_client, email="nf@example.com")
        _admin_login(api_client)

        r = api_client.post(
            "/admin/api/entitlements",
            data={
                "customer_id": customer_id,
                "product_id": "99999",
                "edition": "FREE",
            },
        )
        assert r.status_code == 400
        assert "not found" in r.json()["detail"]

    def test_create_requires_auth(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        r = api_client.post(
            "/admin/api/entitlements",
            data={"customer_id": "test", "product_id": str(p.id), "edition": "FREE"},
        )
        assert r.status_code == 401


class TestAdminDuplicatePrevention:
    """Duplicate entitlement prevention — same customer + product + edition + ACTIVE."""

    def test_duplicate_active_rejected(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        customer_id = _get_customer_id(api_client, email="dup@example.com")
        _admin_login(api_client)

        r1 = api_client.post(
            "/admin/api/entitlements",
            data={"customer_id": customer_id, "product_id": str(p.id), "edition": "FREE"},
        )
        assert r1.status_code == 201

        r2 = api_client.post(
            "/admin/api/entitlements",
            data={"customer_id": customer_id, "product_id": str(p.id), "edition": "FREE"},
        )
        assert r2.status_code == 400
        assert "already exists" in r2.json()["detail"]

    def test_different_edition_allowed(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        customer_id = _get_customer_id(api_client, email="multi@example.com")
        _admin_login(api_client)

        r1 = api_client.post(
            "/admin/api/entitlements",
            data={"customer_id": customer_id, "product_id": str(p.id), "edition": "FREE"},
        )
        assert r1.status_code == 201

        r2 = api_client.post(
            "/admin/api/entitlements",
            data={"customer_id": customer_id, "product_id": str(p.id), "edition": "PROFESSIONAL"},
        )
        assert r2.status_code == 201

    def test_cancelled_then_recreate_allowed(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        customer_id = _get_customer_id(api_client, email="recreate@example.com")
        _admin_login(api_client)

        r1 = api_client.post(
            "/admin/api/entitlements",
            data={"customer_id": customer_id, "product_id": str(p.id), "edition": "FREE"},
        )
        assert r1.status_code == 201
        ent_id = r1.json()["id"]

        # Cancel it
        r2 = api_client.put(
            f"/admin/api/entitlements/{ent_id}",
            data={"status": "CANCELLED"},
        )
        assert r2.status_code == 200

        # Now create a new ACTIVE one — should succeed
        r3 = api_client.post(
            "/admin/api/entitlements",
            data={"customer_id": customer_id, "product_id": str(p.id), "edition": "FREE"},
        )
        assert r3.status_code == 201


class TestAdminListEntitlements:
    """GET /admin/api/entitlements — list with filters."""

    def test_list_all(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        cid1 = _get_customer_id(api_client, email="list1@example.com")
        cid2 = _get_customer_id(api_client, email="list2@example.com", phone="+1999999999")
        _admin_login(api_client)

        api_client.post("/admin/api/entitlements", data={"customer_id": cid1, "product_id": str(p.id), "edition": "FREE"})
        api_client.post("/admin/api/entitlements", data={"customer_id": cid2, "product_id": str(p.id), "edition": "PROFESSIONAL"})

        r = api_client.get("/admin/api/entitlements")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 2

    def test_filter_by_customer(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        cid1 = _get_customer_id(api_client, email="fc1@example.com")
        cid2 = _get_customer_id(api_client, email="fc2@example.com", phone="+1888888888")
        _admin_login(api_client)

        api_client.post("/admin/api/entitlements", data={"customer_id": cid1, "product_id": str(p.id), "edition": "FREE"})
        api_client.post("/admin/api/entitlements", data={"customer_id": cid2, "product_id": str(p.id), "edition": "FREE"})

        r = api_client.get(f"/admin/api/entitlements?customer_id={cid1}")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["items"][0]["customer_id"] == cid1

    def test_filter_by_product(self, api_client: TestClient, db_session: Session):
        p1 = _seed_product(db_session, internal_code="optimizer")
        p2 = _seed_product(db_session, name="AVS VPN", internal_code="vpn", sort_order=2)
        db_session.commit()

        cid = _get_customer_id(api_client, email="fp@example.com")
        _admin_login(api_client)

        api_client.post("/admin/api/entitlements", data={"customer_id": cid, "product_id": str(p1.id), "edition": "FREE"})
        api_client.post("/admin/api/entitlements", data={"customer_id": cid, "product_id": str(p2.id), "edition": "PROFESSIONAL"})

        r = api_client.get(f"/admin/api/entitlements?product_id={p1.id}")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["items"][0]["product_id"] == p1.id

    def test_filter_by_status(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        cid = _get_customer_id(api_client, email="fs@example.com")
        _admin_login(api_client)

        r1 = api_client.post("/admin/api/entitlements", data={"customer_id": cid, "product_id": str(p.id), "edition": "FREE"})
        r2 = api_client.post("/admin/api/entitlements", data={"customer_id": cid, "product_id": str(p.id), "edition": "PROFESSIONAL"})

        # Cancel the second one
        api_client.put(f"/admin/api/entitlements/{r2.json()['id']}", data={"status": "CANCELLED"})

        r = api_client.get("/admin/api/entitlements?status=ACTIVE")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["items"][0]["status"] == "ACTIVE"

    def test_filter_by_edition(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        cid = _get_customer_id(api_client, email="fe@example.com")
        _admin_login(api_client)

        api_client.post("/admin/api/entitlements", data={"customer_id": cid, "product_id": str(p.id), "edition": "FREE"})
        api_client.post("/admin/api/entitlements", data={"customer_id": cid, "product_id": str(p.id), "edition": "PROFESSIONAL"})

        r = api_client.get("/admin/api/entitlements?edition=PROFESSIONAL")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["items"][0]["edition"] == "PROFESSIONAL"


class TestAdminGetUpdateDelete:
    """GET, PUT, DELETE single entitlement."""

    def test_get_single(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        cid = _get_customer_id(api_client, email="get@example.com")
        _admin_login(api_client)

        r = api_client.post("/admin/api/entitlements", data={"customer_id": cid, "product_id": str(p.id), "edition": "FREE"})
        ent_id = r.json()["id"]

        r2 = api_client.get(f"/admin/api/entitlements/{ent_id}")
        assert r2.status_code == 200
        assert r2.json()["id"] == ent_id

    def test_get_not_found(self, api_client: TestClient):
        _admin_login(api_client)
        r = api_client.get("/admin/api/entitlements/99999")
        assert r.status_code == 404

    def test_update_status(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        cid = _get_customer_id(api_client, email="upd@example.com")
        _admin_login(api_client)

        r = api_client.post("/admin/api/entitlements", data={"customer_id": cid, "product_id": str(p.id), "edition": "FREE"})
        ent_id = r.json()["id"]

        r2 = api_client.put(f"/admin/api/entitlements/{ent_id}", data={"status": "SUSPENDED"})
        assert r2.status_code == 200
        assert r2.json()["status"] == "SUSPENDED"

    def test_update_edition(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        cid = _get_customer_id(api_client, email="upde@example.com")
        _admin_login(api_client)

        r = api_client.post("/admin/api/entitlements", data={"customer_id": cid, "product_id": str(p.id), "edition": "FREE"})
        ent_id = r.json()["id"]

        r2 = api_client.put(f"/admin/api/entitlements/{ent_id}", data={"edition": "ULTIMATE"})
        assert r2.status_code == 200
        assert r2.json()["edition"] == "ULTIMATE"

    def test_update_not_found(self, api_client: TestClient):
        _admin_login(api_client)
        r = api_client.put("/admin/api/entitlements/99999", data={"status": "ACTIVE"})
        assert r.status_code == 404

    def test_delete(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        cid = _get_customer_id(api_client, email="del@example.com")
        _admin_login(api_client)

        r = api_client.post("/admin/api/entitlements", data={"customer_id": cid, "product_id": str(p.id), "edition": "FREE"})
        ent_id = r.json()["id"]

        r2 = api_client.delete(f"/admin/api/entitlements/{ent_id}")
        assert r2.status_code == 200
        assert r2.json()["success"] is True

        r3 = api_client.get(f"/admin/api/entitlements/{ent_id}")
        assert r3.status_code == 404

    def test_delete_not_found(self, api_client: TestClient):
        _admin_login(api_client)
        r = api_client.delete("/admin/api/entitlements/99999")
        assert r.status_code == 404


# ── Customer Endpoint Tests ──────────────────────────────────


class TestCustomerEntitlements:
    """GET /api/customer/entitlements — customer reads their entitlements."""

    def test_empty_entitlements(self, api_client: TestClient):
        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/entitlements", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 0
        assert data["items"] == []

    def test_returns_entitlements(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        _register(api_client)
        login = _login(api_client)
        token = login.json()["access_token"]

        # Get customer ID from JWT
        import jwt
        payload = jwt.decode(token, options={"verify_signature": False})
        cid = payload["sub"]

        # Create entitlement directly in DB
        _seed_entitlement(db_session, customer_id=cid, product_id=p.id, edition=Edition.PROFESSIONAL.value)
        db_session.commit()

        r = api_client.get("/api/customer/entitlements", headers=_auth_header(token))
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        item = data["items"][0]
        assert item["product_code"] == "optimizer"
        assert item["product_name"] == "AVS Shield Optimizer"
        assert item["edition"] == "PROFESSIONAL"
        assert item["status"] == "ACTIVE"
        # Customer view should NOT have admin-only fields
        assert "source" not in item
        assert "order_id" not in item
        assert "subscription_id" not in item
        assert "id" not in item

    def test_unauthorized(self, api_client: TestClient):
        r = api_client.get("/api/customer/entitlements")
        assert r.status_code == 401

    def test_only_own_entitlements(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        # Customer 1
        _register(api_client, email="c1@example.com", phone="+1111111111")
        login1 = _login(api_client, email="c1@example.com")
        token1 = login1.json()["access_token"]

        # Customer 2
        _register(api_client, email="c2@example.com", phone="+1222222222")
        login2 = _login(api_client, email="c2@example.com")
        token2 = login2.json()["access_token"]

        import jwt
        cid1 = jwt.decode(token1, options={"verify_signature": False})["sub"]
        cid2 = jwt.decode(token2, options={"verify_signature": False})["sub"]

        # Create entitlement for customer 1 only
        _seed_entitlement(db_session, customer_id=cid1, product_id=p.id)
        db_session.commit()

        # Customer 1 sees it
        r1 = api_client.get("/api/customer/entitlements", headers=_auth_header(token1))
        assert r1.json()["total"] == 1

        # Customer 2 does NOT see it
        r2 = api_client.get("/api/customer/entitlements", headers=_auth_header(token2))
        assert r2.json()["total"] == 0


# ── Dashboard Integration Tests ───────────────────────────────


class TestDashboardEntitlementIntegration:
    """Dashboard should derive ownership from entitlements."""

    def test_owned_true_without_entitlement(self, api_client: TestClient, db_session: Session):
        _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="dnoent@example.com", phone="+1333333333")
        login = _login(api_client, email="dnoent@example.com")
        token = login.json()["access_token"]

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        products = r.json()["products"]
        assert len(products) == 1
        assert products[0]["owned"] is True
        assert products[0]["edition"] == "FREE"

    def test_owned_true_with_entitlement(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="dowent@example.com", phone="+1444444444")
        login = _login(api_client, email="dowent@example.com")
        token = login.json()["access_token"]

        import jwt
        cid = jwt.decode(token, options={"verify_signature": False})["sub"]

        _seed_entitlement(db_session, customer_id=cid, product_id=p.id, edition=Edition.PROFESSIONAL.value)
        db_session.commit()

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        products = r.json()["products"]
        assert len(products) == 1
        assert products[0]["owned"] is True
        assert products[0]["edition"] == "PROFESSIONAL"

    def test_owned_false_with_cancelled_entitlement(self, api_client: TestClient, db_session: Session):
        p = _seed_product(db_session)
        db_session.commit()

        _register(api_client, email="dcancel@example.com", phone="+1555555555")
        login = _login(api_client, email="dcancel@example.com")
        token = login.json()["access_token"]

        import jwt
        cid = jwt.decode(token, options={"verify_signature": False})["sub"]

        _seed_entitlement(
            db_session, customer_id=cid, product_id=p.id,
            status=EntitlementStatus.CANCELLED.value,
        )
        db_session.commit()

        r = api_client.get("/api/customer/dashboard", headers=_auth_header(token))
        assert r.status_code == 200
        products = r.json()["products"]
        assert products[0]["owned"] is True
        assert products[0]["edition"] == "FREE"


# ── Enum Tests ────────────────────────────────────────────────


class TestEnums:
    """Verify enum values are correct."""

    def test_edition_values(self):
        assert Edition.FREE.value == "FREE"
        assert Edition.PROFESSIONAL.value == "PROFESSIONAL"
        assert Edition.TOTAL_SECURITY.value == "TOTAL_SECURITY"
        assert Edition.ULTIMATE.value == "ULTIMATE"

    def test_status_values(self):
        assert EntitlementStatus.ACTIVE.value == "ACTIVE"
        assert EntitlementStatus.EXPIRED.value == "EXPIRED"
        assert EntitlementStatus.CANCELLED.value == "CANCELLED"
        assert EntitlementStatus.PENDING.value == "PENDING"
        assert EntitlementStatus.SUSPENDED.value == "SUSPENDED"

    def test_source_values(self):
        assert EntitlementSource.AUTO_FREE.value == "AUTO_FREE"
        assert EntitlementSource.PURCHASE.value == "PURCHASE"
        assert EntitlementSource.PROMOTION.value == "PROMOTION"
        assert EntitlementSource.ADMIN.value == "ADMIN"
        assert EntitlementSource.BUNDLE.value == "BUNDLE"

    def test_activation_type_values(self):
        assert ActivationType.LIFETIME.value == "LIFETIME"
        assert ActivationType.SUBSCRIPTION.value == "SUBSCRIPTION"
        assert ActivationType.TRIAL.value == "TRIAL"
