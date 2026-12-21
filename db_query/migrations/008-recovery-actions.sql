-- Run as schema owner after 007. Grant API insert on request columns only.
BEGIN;
CREATE TABLE taskbot_app.recovery_job (
    job_id uuid PRIMARY KEY,
    event_id uuid NOT NULL,
    operator_id text NOT NULL,
    action text NOT NULL CHECK (action IN ('confirmed','no-sale','drain')),
    expected_state text NOT NULL,
    receipt_time timestamptz,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','refused','check_required')),
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    CHECK ((action = 'confirmed') = (receipt_time IS NOT NULL)),
    CHECK ((action = 'drain' AND expected_state IN ('confirmed','pending_delivery'))
        OR (action <> 'drain' AND expected_state = 'needs_receipt_check'))
);
CREATE UNIQUE INDEX recovery_pending ON taskbot_app.recovery_job (event_id)
    WHERE status IN ('queued','running');
CREATE FUNCTION taskbot_app.grant_recovery_access(api_role name, writer_role name)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    EXECUTE format('GRANT SELECT, INSERT (job_id,event_id,operator_id,action,expected_state,receipt_time) ON taskbot_app.recovery_job TO %I',api_role);
    EXECUTE format('GRANT SELECT, UPDATE (status,finished_at) ON taskbot_app.recovery_job TO %I',writer_role);
END;
$$;
REVOKE ALL ON FUNCTION taskbot_app.grant_recovery_access(name,name) FROM PUBLIC;
COMMIT;
