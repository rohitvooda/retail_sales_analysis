-- Defense-in-depth PostgreSQL Row-Level Security (RLS) policy script.
-- Run this on PostgreSQL after creating tables (via Alembic or init_db).
-- In production, set `SET LOCAL app.current_shop_id = '<shop_id>'` at the start
-- of each authenticated request transaction so even a raw SQL bug cannot leak
-- another shop's rows.

DO $$
DECLARE
    tbl TEXT;
    tables TEXT[] := ARRAY[
        'users',
        'subscriptions',
        'usage_records',
        'payment_events',
        'products',
        'sales_records',
        'inventory_snapshots',
        'forecast_runs',
        'forecast_results',
        'reorder_recommendations',
        'drift_reports'
    ];
BEGIN
    FOREACH tbl IN ARRAY tables LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('DROP POLICY IF EXISTS shop_isolation_policy ON %I;', tbl);
        EXECUTE format(
            'CREATE POLICY shop_isolation_policy ON %I '
            'USING (shop_id = NULLIF(current_setting(''app.current_shop_id'', true), '''')::int) '
            'WITH CHECK (shop_id = NULLIF(current_setting(''app.current_shop_id'', true), '''')::int);',
            tbl
        );
    END LOOP;
END $$;
