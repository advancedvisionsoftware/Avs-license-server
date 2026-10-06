"""enable Row-Level Security on tables created after 0025

Revision ID: 0037b8c9d0e1
Revises: 0036a7b8c9d0
Create Date: 2026-10-07 00:00:00

Migration 0025 enabled RLS on all tables that existed at the time.
Tables created afterwards were missed and are flagged by the Supabase
Security Advisor (rls_disabled_in_public):

  - admin_users                    (0029)
  - support_tickets                (0030)
  - ticket_messages                (0030)
  - device_tombstones              (0033)
  - notifications                  (0035)
  - device_notification_deliveries (0035)

Same approach as 0025: the backend connects via the service role (which
bypasses RLS), so enabling RLS + an explicit deny-all policy for
anon/authenticated closes the public REST API vector without affecting
application functionality.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op


revision: str = "0037b8c9d0e1"
down_revision: Union[str, None] = "0036a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Tables created after migration 0025 that still lack RLS.
TABLES: list[str] = [
    "admin_users",
    "support_tickets",
    "ticket_messages",
    "device_tombstones",
    "notifications",
    "device_notification_deliveries",
]


def upgrade() -> None:
    # RLS is PostgreSQL-only — skip on SQLite (test database).
    if op.get_bind().dialect.name != "postgresql":
        return

    # ── 1. Enable + force RLS on every new table ──────────────
    for table in TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')

    # ── 2. Drop any default / permissive policies ─────────────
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

    # ── 3. Explicitly deny anon and authenticated roles ───────
    for table in TABLES:
        op.execute(f"""
            CREATE POLICY "deny_all_anon_{table}"
            ON "{table}"
            FOR ALL
            TO anon, authenticated
            USING (false)
            WITH CHECK (false)
        """)

    # ── 4. Revoke direct table privileges ─────────────────────
    for table in TABLES:
        op.execute(f'REVOKE ALL ON "{table}" FROM anon')
        op.execute(f'REVOKE ALL ON "{table}" FROM authenticated')

    # ── 5. Revoke sequence privileges (needed for INSERT) ─────
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon")
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM authenticated")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return

    for table in TABLES:
        op.execute(f'DROP POLICY IF EXISTS "deny_all_anon_{table}" ON "{table}"')
        op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
        op.execute(f'GRANT ALL ON "{table}" TO anon')
        op.execute(f'GRANT ALL ON "{table}" TO authenticated')

    op.execute("GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO anon")
    op.execute("GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO authenticated")
