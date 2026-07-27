"""Tests for database connectivity, migration, and table structure.

Validates the new subscription-based architecture:
- customer_accounts (customers)
- customer_subscriptions (subscriptions)
- customer_entitlements (PRO entitlements)
- entitlement_licenses (professional licenses)
- devices (devices bound to professional licenses)
- products / product_downloads / product_releases
- customer_notes, settings, audit_logs
"""

from __future__ import annotations

from sqlalchemy import inspect, text

from app.database.connection import engine


def test_database_connected() -> None:
    """The database should be reachable."""
    with engine.connect() as conn:
        result = conn.execute(text("SELECT 1"))
        assert result.fetchone()[0] == 1


def test_migration_version_recorded() -> None:
    """The alembic_version table should contain the latest revision."""
    with engine.connect() as conn:
        result = conn.execute(text("SELECT version_num FROM alembic_version"))
        row = result.fetchone()
        assert row is not None
        assert row[0] == "0020a1b2c3d4"


def test_all_tables_created() -> None:
    """All expected tables should exist after migration."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    expected = {
        "customer_accounts",
        "customer_subscriptions",
        "customer_entitlements",
        "customer_notes",
        "entitlement_licenses",
        "devices",
        "products",
        "product_downloads",
        "product_releases",
        "settings",
        "audit_logs",
        "orders",
    }
    assert expected.issubset(tables)


def test_legacy_tables_dropped() -> None:
    """Legacy tables should no longer exist."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    legacy = {"users", "licenses", "license_plans", "activations", "releases", "release_downloads"}
    assert not (legacy & tables), f"Legacy tables still exist: {legacy & tables}"


def test_customer_accounts_columns() -> None:
    """Verify customer_accounts has required columns."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("customer_accounts")}
    expected = {
        "id", "email", "phone_number", "password_hash",
        "first_name", "last_name", "display_name",
        "account_status", "email_verified", "phone_verified",
        "marketing_email_consent", "marketing_sms_consent",
        "created_at", "updated_at", "last_login",
    }
    assert expected.issubset(columns)


def test_customer_subscriptions_columns() -> None:
    """Verify customer_subscriptions has required columns."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("customer_subscriptions")}
    expected = {
        "id", "uuid", "customer_id", "plan", "status",
        "started_at", "expires_at", "ended_at", "upgrade_reason",
        "created_at", "updated_at",
    }
    assert expected.issubset(columns)


def test_entitlement_licenses_columns() -> None:
    """Verify entitlement_licenses has required columns."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("entitlement_licenses")}
    expected = {
        "id", "uuid", "license_key", "customer_id",
        "entitlement_id", "product_id", "edition", "status",
        "activation_type", "issued_at", "expires_at",
        "signature", "created_at", "updated_at",
    }
    assert expected.issubset(columns)


def test_devices_columns() -> None:
    """Verify devices has required columns."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("devices")}
    expected = {
        "id", "license_id", "device_fingerprint",
        "device_name", "windows_version", "app_version",
        "activated_at", "last_seen", "status",
        "created_at", "updated_at",
    }
    assert expected.issubset(columns)


def test_audit_logs_columns() -> None:
    """Verify audit_logs has required columns."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("audit_logs")}
    expected = {
        "id", "timestamp", "action", "entity_type", "entity_id",
        "description", "performed_by", "license_id", "device_id",
        "metadata",
    }
    assert expected.issubset(columns)


def test_foreign_keys_correct() -> None:
    """Verify foreign key constraints point to the correct tables."""
    inspector = inspect(engine)

    sub_fks = inspector.get_foreign_keys("customer_subscriptions")
    fk_targets = {fk["referred_table"] for fk in sub_fks}
    assert "customer_accounts" in fk_targets

    device_fks = inspector.get_foreign_keys("devices")
    fk_targets = {fk["referred_table"] for fk in device_fks}
    assert "entitlement_licenses" in fk_targets

    audit_fks = inspector.get_foreign_keys("audit_logs")
    fk_targets = {fk["referred_table"] for fk in audit_fks}
    assert "entitlement_licenses" in fk_targets
    assert "devices" in fk_targets


def test_products_max_devices_column() -> None:
    """Verify products table has max_devices column."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("products")}
    assert "max_devices" in columns


def test_partial_unique_indexes_exist() -> None:
    """Verify partial unique indexes for active subscriptions and licenses."""
    inspector = inspect(engine)

    sub_indexes = {idx["name"] for idx in inspector.get_indexes("customer_subscriptions")}
    assert "uq_active_subscription" in sub_indexes

    lic_indexes = {idx["name"] for idx in inspector.get_indexes("entitlement_licenses")}
    assert "uq_active_license" in lic_indexes
