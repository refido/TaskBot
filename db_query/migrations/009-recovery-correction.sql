-- Run as schema owner after 008. Audit of the owner's manual correction
-- (TASKBOT_REKAP_MANUAL_CORRECTION, manual correction plan, re-baseline RB2).
-- One row per correction job, kept indefinitely (Manual correction Q8). It holds
-- event, run and job IDs and fixed codes only: no customer number, name or receipt.
BEGIN;
ALTER TABLE taskbot_app.recovery_job DROP CONSTRAINT recovery_job_status_check;
ALTER TABLE taskbot_app.recovery_job ADD CONSTRAINT recovery_job_status_check
    CHECK (status IN ('queued','running','succeeded','refused','check_required','cancelled'));
CREATE TABLE taskbot_app.recovery_correction (
    job_id uuid PRIMARY KEY REFERENCES taskbot_app.recovery_job (job_id),
    event_id uuid NOT NULL,
    operator_id text NOT NULL,
    decision text NOT NULL CHECK (decision = 'no_sale'),
    reason_code text NOT NULL CHECK (reason_code = 'owner_no_sale'),
    rule_version text NOT NULL CHECK (rule_version = 'owner/1'),
    preview_fingerprint text NOT NULL CHECK (preview_fingerprint ~ '^[0-9a-f]{64}$'),
    checks text[] NOT NULL CHECK (checks <@ ARRAY[
        'rekap_day_checked','full_number_searched','no_row_in_window',
        'matching_row_explained']::text[]),
    warnings text[] NOT NULL CHECK (warnings <@ ARRAY[
        'rekap_found_match','report_row_missing','no_rekap_check']::text[]),
    source text NOT NULL CHECK (source IN ('gui','api')),
    application_run_id uuid,
    report_run_reference text
        CHECK (report_run_reference ~ '^[0-9]{8}_[0-9]{6}_[0-9a-f]{4}$'),
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    started_at timestamptz,
    finished_at timestamptz,
    applied_fingerprint text CHECK (applied_fingerprint ~ '^[0-9a-f]{64}$'),
    result_code text CHECK (result_code ~ '^[a-z_]{1,64}$'),
    changes text[] CHECK (changes <@ ARRAY[
        'journal_removed','report_corrected','report_already_corrected',
        'report_not_corrected','batch_settled','hold_settled']::text[])
);
CREATE INDEX recovery_correction_event ON taskbot_app.recovery_correction (event_id, requested_at);
-- Cancel only a queued correction. The worker claims a job with FOR UPDATE, so a
-- job it already runs is never cancelled.
CREATE FUNCTION taskbot_app.cancel_recovery_correction(requested_job uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    UPDATE taskbot_app.recovery_job SET status = 'cancelled', finished_at = clock_timestamp()
    WHERE job_id = requested_job AND status = 'queued'
      AND EXISTS (SELECT FROM taskbot_app.recovery_correction AS c WHERE c.job_id = requested_job);
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    UPDATE taskbot_app.recovery_correction
    SET result_code = 'cancelled', finished_at = clock_timestamp()
    WHERE job_id = requested_job;
    RETURN true;
END;
$$;
REVOKE ALL ON FUNCTION taskbot_app.cancel_recovery_correction(uuid) FROM PUBLIC;
CREATE FUNCTION taskbot_app.grant_correction_access(api_role name, writer_role name)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    EXECUTE format('GRANT SELECT, INSERT (job_id,event_id,operator_id,decision,reason_code,rule_version,preview_fingerprint,checks,warnings,source,application_run_id,report_run_reference) ON taskbot_app.recovery_correction TO %I',api_role);
    EXECUTE format('GRANT SELECT, UPDATE (started_at,finished_at,applied_fingerprint,result_code,changes) ON taskbot_app.recovery_correction TO %I',writer_role);
    EXECUTE format('GRANT EXECUTE ON FUNCTION taskbot_app.cancel_recovery_correction(uuid) TO %I',api_role);
END;
$$;
REVOKE ALL ON FUNCTION taskbot_app.grant_correction_access(name,name) FROM PUBLIC;
COMMIT;
