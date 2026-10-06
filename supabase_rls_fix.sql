-- ═══════════════════════════════════════════════════════════════════
-- AVS Shield — Supabase RLS Security Fix
-- ═══════════════════════════════════════════════════════════════════
-- Run this in the Supabase Dashboard → SQL Editor.
--
-- Fixes:
--   1. rls_disabled_in_public       — enables RLS on all tables
--   2. sensitive_columns_exposed    — denies all access to anon/authenticated
--
-- The AVS License Server backend uses the **service role** key which
-- bypasses RLS, so all application functionality continues to work.
-- This only closes the public REST API vector.
-- ═══════════════════════════════════════════════════════════════════

-- List of all application tables
DO $$
DECLARE
    tbl TEXT;
    tables TEXT[] := ARRAY[
        'audit_logs',
        'customer_accounts',
        'customer_configurations',
        'customer_entitlements',
        'customer_notes',
        'customer_subscriptions',
        'devices',
        'entitlement_licenses',
        'maintenance_schedules',
        'orders',
        'products',
        'product_downloads',
        'product_releases',
        'settings',
        -- Tables created after migration 0025 (added in 0037)
        'admin_users',
        'support_tickets',
        'ticket_messages',
        'device_tombstones',
        'notifications',
        'device_notification_deliveries'
    ];
    pol RECORD;
BEGIN
    FOREACH tbl IN ARRAY tables LOOP
        -- 1. Drop any existing policies (including Supabase auto-created ones)
        FOR pol IN
            SELECT policyname
            FROM pg_policies
            WHERE schemaname = 'public' AND tablename = tbl
        LOOP
            EXECUTE format('DROP POLICY IF EXISTS %I ON %I', pol.policyname, tbl);
        END LOOP;

        -- 2. Enable RLS
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', tbl);

        -- 3. Force RLS even for table owners
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', tbl);

        -- 4. Create explicit deny-all policy for anon and authenticated
        EXECUTE format(
            'CREATE POLICY "deny_all_%s" ON %I FOR ALL TO anon, authenticated USING (false) WITH CHECK (false)',
            tbl, tbl
        );

        -- 5. Revoke all direct privileges
        EXECUTE format('REVOKE ALL ON %I FROM anon', tbl);
        EXECUTE format('REVOKE ALL ON %I FROM authenticated', tbl);
    END LOOP;

    -- 6. Revoke sequence privileges
    REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon;
    REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM authenticated;

    RAISE NOTICE 'RLS enabled and public access revoked on % tables', array_length(tables, 1);
END $$;
