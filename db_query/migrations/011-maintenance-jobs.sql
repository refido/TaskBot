-- Run as the taskbot_app schema owner after 004. One queue for the owner's maintenance
-- requests (parity plan, step I1): the API adds a job, the worker runs it once.
-- A row holds IDs, fixed codes, counts and digests: no customer number, name or path.
-- It does not hold the older dedupe_job, recovery_job and recovery_correction.
--
-- Then run, with DB_API_USER and DB_USER from .env:
--   SELECT taskbot_app.grant_maintenance_access('<DB_API_USER>', '<DB_USER>');
BEGIN;
CREATE TABLE taskbot_app.maintenance_job (
    job_id uuid PRIMARY KEY,
    kind text NOT NULL
        CHECK (kind IN ('database_init','report_sync','session_export','rekap_capture')),
    -- No foreign keys: a job stays readable after its operator or run is gone.
    operator_id text CHECK ((operator_id IS NULL) = (kind = 'database_init')),
    run_id uuid CHECK ((run_id IS NULL) = (kind <> 'report_sync')),
    request_key bytea NOT NULL CHECK (octet_length(request_key) = 32),
    request_digest bytea NOT NULL CHECK (octet_length(request_digest) = 32),
    -- What the API saw when it accepted the request, for the worker to check again.
    request jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(request) = 'object'),
    -- Who asked, for the shop-login kinds. A label of the client, not an identity.
    client_label text CHECK (client_label IN ('gui','api','cli')),
    confirmation text CHECK (confirmation = 'owner_passphrase'),
    windows_account text CHECK (length(windows_account) BETWEEN 1 AND 256),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN
        ('queued','running','succeeded','failed','refused','expired','interrupted','cancelled')),
    result_code text CHECK (result_code ~ '^[a-z_]{1,64}$'),
    result jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(result) = 'object'),
    -- How often the worker had to put the job back because something else was busy.
    -- A shop-login job gets one attempt, so it never goes back.
    waits integer NOT NULL DEFAULT 0
        CHECK (waits >= 0 AND (waits = 0 OR kind IN ('database_init','report_sync'))),
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    started_at timestamptz,
    finished_at timestamptz,
    UNIQUE (kind, request_key),
    CHECK (expires_at > queued_at AND expires_at <= queued_at + interval '24 hours'),
    CHECK ((state IN ('queued','running')) = (finished_at IS NULL)),
    CHECK ((state IN ('queued','running')) = (result_code IS NULL)),
    CHECK (state <> 'queued' OR started_at IS NULL),
    CHECK (state <> 'running' OR started_at IS NOT NULL)
);
CREATE INDEX maintenance_job_queue ON taskbot_app.maintenance_job (waits, queued_at, job_id)
    WHERE state = 'queued';
-- One open request for the database and for each run.
CREATE UNIQUE INDEX maintenance_job_open_sync ON taskbot_app.maintenance_job (run_id)
    WHERE kind = 'report_sync' AND state IN ('queued','running');
CREATE UNIQUE INDEX maintenance_job_open_init ON taskbot_app.maintenance_job (kind)
    WHERE kind = 'database_init' AND state IN ('queued','running');
-- One job at a time may sign in to the shop, whichever of the two kinds it is.
CREATE UNIQUE INDEX maintenance_job_shop_login ON taskbot_app.maintenance_job ((true))
    WHERE kind IN ('session_export','rekap_capture') AND state IN ('queued','running');
-- The API cannot change a job. These two functions do the only changes it may ask for.
-- A job that nobody started in time must never start later, for example after a restart.
CREATE FUNCTION taskbot_app.expire_maintenance_jobs()
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
    UPDATE taskbot_app.maintenance_job
    SET state = 'expired', result_code = 'expired', finished_at = clock_timestamp()
    WHERE state = 'queued' AND expires_at <= clock_timestamp();
$$;
-- Only a queued job. The worker marks a job as running before it does anything.
CREATE FUNCTION taskbot_app.cancel_maintenance_job(requested_job uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    UPDATE taskbot_app.maintenance_job
    SET state = 'cancelled', result_code = 'cancelled', finished_at = clock_timestamp()
    WHERE job_id = requested_job AND state = 'queued';
    RETURN FOUND;
END;
$$;
-- A report must not bring back a row that deduplication removed. The writer sees only
-- when that was, not the archive: that holds whole customer rows.
CREATE FUNCTION taskbot_app.deduplicated_customers(operator_table text, numbers bigint[])
RETURNS TABLE (customer_number bigint, archived_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF to_regclass('taskbot_app.dedupe_archive') IS NULL THEN
        RETURN;  -- Migration 006 is not installed, so nothing was removed.
    END IF;
    RETURN QUERY EXECUTE
        'SELECT a.customer_number, max(a.archived_at) FROM taskbot_app.dedupe_archive AS a '
        'WHERE a.source_table = $1 AND a.customer_number = ANY($2) AND a.restored_at IS NULL '
        'GROUP BY a.customer_number'
        USING operator_table, numbers;
END;
$$;
REVOKE ALL ON FUNCTION taskbot_app.expire_maintenance_jobs() FROM PUBLIC;
REVOKE ALL ON FUNCTION taskbot_app.cancel_maintenance_job(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION taskbot_app.deduplicated_customers(text, bigint[]) FROM PUBLIC;
CREATE FUNCTION taskbot_app.grant_maintenance_access(api_role name, writer_role name)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF api_role IS NULL OR writer_role IS NULL OR api_role = writer_role
       OR api_role = CURRENT_USER OR pg_has_role(api_role, CURRENT_USER, 'MEMBER')
       OR pg_has_role(api_role, writer_role, 'MEMBER') THEN
        RAISE EXCEPTION 'Maintenance jobs require separate logins without inherited writer or owner access.';
    END IF;
    EXECUTE format('GRANT SELECT, INSERT (job_id, kind, operator_id, run_id, request_key, request_digest, request, client_label, confirmation, windows_account, expires_at) ON taskbot_app.maintenance_job TO %I', api_role);
    EXECUTE format('GRANT SELECT, UPDATE (state, result_code, result, waits, started_at, finished_at) ON taskbot_app.maintenance_job TO %I', writer_role);
    EXECUTE format('GRANT EXECUTE ON FUNCTION taskbot_app.expire_maintenance_jobs() TO %I, %I', api_role, writer_role);
    EXECUTE format('GRANT EXECUTE ON FUNCTION taskbot_app.cancel_maintenance_job(uuid) TO %I', api_role);
    EXECUTE format('GRANT EXECUTE ON FUNCTION taskbot_app.deduplicated_customers(text, bigint[]) TO %I', writer_role);
END;
$$;
REVOKE ALL ON FUNCTION taskbot_app.grant_maintenance_access(name, name) FROM PUBLIC;
COMMIT;
