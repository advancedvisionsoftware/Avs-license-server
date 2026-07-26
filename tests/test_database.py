"""Tests for database connectivity, migration, and table structure."""

from __future__ import annotations

from sqlalchemy import inspect, text

from app.database.connection import engine


def test_database_connected() -> None:
    """The test SQLite database should be reachable."""
    with engine.connect() as conn:
        result = conn.execute(text("SELECT 1"))
        assert result.fetchone()[0] == 1


def test_migration_version_recorded() -> None:
    """The alembic_version table should contain the latest revision."""
    with engine.connect() as conn:
        result = conn.execute(text("SELECT version_num FROM alembic_version"))
        row = result.fetchone()
        assert row is not None
        assert row[0] == "0016d3e4f5a6"


def test_all_tables_created() -> None:
    """All six expected tables should exist after migration."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    expected = {"users", "license_plans", "licenses", "devices", "activations", "audit_logs", "customer_notes", "products", "releases", "release_downloads", "settings", "customer_accounts", "product_downloads", "customer_entitlements", "product_releases", "entitlement_licenses", "customer_plans"}
    assert expected.issubset(tables)


def test_users_table_columns() -> None:
    """Verify the users table has all required columns."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("users")}
    expected = {"id", "email", "first_name", "last_name", "company", "phone", "country", "address", "city", "state", "postal_code", "notes", "status", "created_at", "updated_at"}
    assert expected.issubset(columns)


def test_licenses_table_columns() -> None:
    """Verify the licenses table has all required columns."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("licenses")}
    expected = {
        "id",
        "license_key",
        "user_id",
        "plan_id",
        "status",
        "activation_date",
        "expiry_date",
        "grace_expiry",
        "created_at",
        "updated_at",
    }
    assert expected.issubset(columns)


def test_devices_table_columns() -> None:
    """Verify the devices table has all required columns."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("devices")}
    expected = {
        "id",
        "license_id",
        "device_fingerprint",
        "device_name",
        "windows_version",
        "app_version",
        "activated_at",
        "last_seen",
        "status",
        "created_at",
        "updated_at",
    }
    assert expected.issubset(columns)


def test_license_plans_table_columns() -> None:
    """Verify the license_plans table has all required columns."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("license_plans")}
    expected = {
        "id",
        "name",
        "duration_days",
        "max_devices",
        "description",
        "is_active",
        "created_at",
        "updated_at",
    }
    assert expected.issubset(columns)


def test_activations_table_columns() -> None:
    """Verify the activations table has all required columns."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("activations")}
    expected = {
        "id",
        "license_id",
        "device_id",
        "activated_at",
        "deactivated_at",
        "status",
        "created_at",
    }
    assert expected.issubset(columns)


def test_audit_logs_table_columns() -> None:
    """Verify the audit_logs table has all required columns."""
    inspector = inspect(engine)
    columns = {col["name"] for col in inspector.get_columns("audit_logs")}
    expected = {
        "id",
        "timestamp",
        "action",
        "entity_type",
        "entity_id",
        "description",
        "performed_by",
        "license_id",
        "device_id",
        "metadata",
    }
    assert expected.issubset(columns)


def test_foreign_keys_exist() -> None:
    """Verify that foreign key constraints were created."""
    inspector = inspect(engine)

    license_fks = inspector.get_foreign_keys("licenses")
    fk_targets = {fk["referred_table"] for fk in license_fks}
    assert "users" in fk_targets
    assert "license_plans" in fk_targets

    device_fks = inspector.get_foreign_keys("devices")
    fk_targets = {fk["referred_table"] for fk in device_fks}
    assert "licenses" in fk_targets

    activation_fks = inspector.get_foreign_keys("activations")
    fk_targets = {fk["referred_table"] for fk in activation_fks}
    assert "licenses" in fk_targets
    assert "devices" in fk_targets

    audit_fks = inspector.get_foreign_keys("audit_logs")
    fk_targets = {fk["referred_table"] for fk in audit_fks}
    assert "users" in fk_targets
    assert "licenses" in fk_targets
    assert "devices" in fk_targets
