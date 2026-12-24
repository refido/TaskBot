-- Stop API and worker first. This drops the list of maintenance requests and their
-- results. What a finished job did stays: created tables and synchronized rows.
-- It refuses while a job is marked running, because the worker may still be writing.
BEGIN;
LOCK TABLE taskbot_app.maintenance_job IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (SELECT FROM taskbot_app.maintenance_job WHERE state = 'running') THEN
        RAISE EXCEPTION 'A maintenance job is running. Let the worker finish it, or start the worker once so that it marks the job interrupted.';
    END IF;
END;
$$;
DROP FUNCTION taskbot_app.grant_maintenance_access(name, name);
DROP FUNCTION taskbot_app.deduplicated_customers(text, bigint[]);
DROP FUNCTION taskbot_app.cancel_maintenance_job(uuid);
DROP FUNCTION taskbot_app.expire_maintenance_jobs();
DROP TABLE taskbot_app.maintenance_job;
COMMIT;
