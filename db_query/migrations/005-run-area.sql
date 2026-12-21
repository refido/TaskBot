-- Upgrade an installed operator API schema. Run as the owner of taskbot_app.run.
BEGIN;

ALTER TABLE taskbot_app.run
    ADD COLUMN IF NOT EXISTS area text,
    ADD COLUMN IF NOT EXISTS outside_sales jsonb;

DO $migration$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_constraint
        WHERE conrelid = 'taskbot_app.run'::regclass AND conname = 'run_database_area_check'
    ) THEN
        ALTER TABLE taskbot_app.run ADD CONSTRAINT run_database_area_check CHECK (
        (area IS NULL OR (source = 'database_queue' AND area IN ('inside', 'outside')))
        AND ((area IS NOT DISTINCT FROM 'outside') = (outside_sales IS NOT NULL))
        AND (outside_sales IS NULL OR (
            jsonb_typeof(outside_sales) = 'object'
            AND outside_sales ?& ARRAY['inside', 'outside', 'closed']
            AND outside_sales - ARRAY['inside', 'outside', 'closed'] = '{}'::jsonb
            AND (outside_sales -> 'inside')::text ~ '^[0-9]+$'
            AND (outside_sales -> 'outside')::text ~ '^[0-9]+$'
            AND jsonb_typeof(outside_sales -> 'closed') = 'boolean'
        ))
    );
    END IF;
END;
$migration$;

COMMIT;
