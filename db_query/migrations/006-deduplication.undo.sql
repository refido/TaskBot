BEGIN;

LOCK TABLE taskbot_app.dedupe_job, taskbot_app.dedupe_archive IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM taskbot_app.dedupe_archive) THEN
        RAISE EXCEPTION 'The deduplication archive contains rows. Retain the migration.';
    END IF;
    IF EXISTS (SELECT FROM taskbot_app.dedupe_job WHERE status = 'queued') THEN
        RAISE EXCEPTION 'Complete queued deduplication jobs before undoing migration 006.';
    END IF;
END;
$$;

DROP FUNCTION taskbot_app.restore_dedupe_row(uuid, text, text);
DROP FUNCTION taskbot_app.grant_deduplication_access(name, name);
DROP FUNCTION taskbot_app.cancel_dedupe_job(uuid);
DROP FUNCTION taskbot_app.purge_deduplication_plans();
DROP TABLE taskbot_app.dedupe_archive, taskbot_app.dedupe_job, taskbot_app.dedupe_plan;
COMMIT;
