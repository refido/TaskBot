-- Removes stored area and sales options. Cancel queued outside runs before reverting.
BEGIN;

-- Prevent a new outside run from being queued between this check and the ALTER.
LOCK TABLE taskbot_app.run IN ACCESS EXCLUSIVE MODE;

DO $migration$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_catalog.pg_attribute
        WHERE attrelid = 'taskbot_app.run'::regclass
            AND attname = 'area' AND NOT attisdropped
    ) THEN
        IF EXISTS (
            SELECT 1 FROM taskbot_app.run
            WHERE area = 'outside' AND status IN ('queued', 'running')
        ) THEN
            RAISE EXCEPTION
                'Cancel queued outside runs first and wait for running outside runs to finish before undoing migration 005.';
        END IF;
    END IF;
END;
$migration$;

ALTER TABLE taskbot_app.run
    DROP CONSTRAINT IF EXISTS run_database_area_check,
    DROP COLUMN IF EXISTS outside_sales,
    DROP COLUMN IF EXISTS area;

COMMIT;
