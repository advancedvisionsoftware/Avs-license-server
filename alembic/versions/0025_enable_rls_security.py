"""enable Row-Level Security on all tables

Revision ID: 0025c7d8e9f0
Revises: 0024b5c6d7e8
Create Date: 2026-08-03 12:00:00

Enables PostgreSQL Row-Level Security (RLS) on every application table
to fix the Supabase security advisory (rls_disabled_in_public +
sensitive_columns_exposed).

The AVS License Server connects to the database via the **service role**
(which bypasses RLS), so all application functionality is preserved.
The anon/authenticated Supabase API roles are explicitly denied all
access, closing the public REST API vector.

Tables covered:
  - audit_logs
  - customer_accounts        (contains password_hash, email, phone_number, tokens)
  - customer_configurations
  - customer_entitlements
  - customer_notes
  - customer_subscriptions
  - devices
  - entitlement_licenses
  - maintenance_schedules
  - orders
  - products
  - product_downloads
  - product_releases
  - settings
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0025c7d8e9f0"
down_revision: Union[str, None] = "0024b5c6d7e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Every table that needs RLS enabled.
TABLES: list[str] = [
    "audit_logs",
    "customer_accounts",
    "customer_configurations",
    "customer_entitlements",
    "customer_notes",
    "customer_subscriptions",
    "devices",
    "entitlement_licenses",
    "maintenance_schedules",
    "orders",
    "products",
    "product_downloads",
    "product_releases",
    "settings",
]


def upgrade() -> None:
    # RLS is PostgreSQL-only — skip on SQLite (test database).
    if op.get_bind().dialect.name != "postgresql":
        return

    # ── 1. Enable RLS on every table ──────────────────────────
    # Once RLS is enabled, the default behaviour is to DENY all rows
    # to any role that is subject to RLS (anon, authenticated).
    # The service role bypasses RLS entirely, so the backend keeps working.
    for table in TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')

    # ── 2. Force RLS even for table owners ────────────────────
    # This ensures that even the table owner (typically postgres) is
    # subject to RLS policies. The service role still bypasses RLS
    # because it has BYPASSRLS attribute.
    for table in TABLES:
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')

    # ── 3. Drop any default / permissive policies that Supabase
    #        may have auto-created ──────────────────────────────
    # Supabase sometimes creates a "allow all" policy for the anon
    # role when RLS is first enabled. We explicitly drop any such
    # policies to ensure no public access remains.
    for table in TABLES:
        op.execute(f"""
            DO $$
            DECLARE
                r RECORD;
            BEGIN
                FOR r IN
                    SELECT policyname
                    FROM pg_policies
                    WHERE schemaname = 'public'
                      AND tablename = '{table}'
                LOOP
                    EXECUTE format('DROP POLICY IF EXISTS %I ON {table}', r.policyname);
                END LOOP;
            END $$;
        """)

    # ── 4. Explicitly deny anon and authenticated roles ───────
    # Create a restrictive policy that denies ALL operations for
    # anon and authenticated roles. Belt-and-suspenders: even though
    # RLS with no policies defaults to deny-all, this makes the
    # intent explicit and survives future Supabase platform changes.
    for table in TABLES:
        op.execute(f"""
            CREATE POLICY "deny_all_anon_{table}"
            ON "{table}"
            FOR ALL
            TO anon, authenticated
            USING (false)
            WITH CHECK (false)
        """)

    # ── 5. Revoke direct table privileges from anon/authenticated
    #        (Supabase grants these by default) ─────────────────
    for table in TABLES:
        op.execute(f'REVOKE ALL ON "{table}" FROM anon')
        op.execute(f'REVOKE ALL ON "{table}" FROM authenticated')

    # ── 6. Revoke sequence privileges (needed for INSERT) ─────
    # Supabase grants USAGE on sequences to anon/authenticated by default.
    # Revoke them so that even if table policies were bypassed, INSERTs
    # would fail due to lack of sequence access.
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon")
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM authenticated")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return

    # Remove the deny policies
    for table in TABLES:
        op.execute(f'DROP POLICY IF EXISTS "deny_all_anon_{table}" ON "{table}"')

    # Disable RLS
    for table in TABLES:
        op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')

    # Restore default Supabase grants (for local dev / rollback)
    for table in TABLES:
        op.execute(f'GRANT ALL ON "{table}" TO anon')
        op.execute(f'GRANT ALL ON "{table}" TO authenticated')

    op.execute("GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO anon")
    op.execute("GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO authenticated")
