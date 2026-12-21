-- Archive the audit before rollback. Stop API and worker first. A cancelled job
-- becomes refused, which 008 allows; nothing it requested was applied.
BEGIN;
-- No job may be queued or claimed while the audit goes away.
LOCK TABLE taskbot_app.recovery_job IN EXCLUSIVE MODE;
-- Fail closed. Without its audit row a correction job looks like a legacy no-sale
-- job, which the worker would run without the switch, the preview fingerprint or the
-- 60-minute rule. A queued correction is refused; one found running needs a check and
-- is never repeated, as at a worker restart.
UPDATE taskbot_app.recovery_job AS j
SET status = CASE j.status WHEN 'queued' THEN 'refused' ELSE 'check_required' END,
    finished_at = clock_timestamp()
FROM taskbot_app.recovery_correction AS c
WHERE c.job_id = j.job_id AND j.status IN ('queued', 'running');
DROP FUNCTION taskbot_app.grant_correction_access(name,name);
DROP FUNCTION taskbot_app.cancel_recovery_correction(uuid);
DROP TABLE taskbot_app.recovery_correction;
UPDATE taskbot_app.recovery_job SET status = 'refused' WHERE status = 'cancelled';
ALTER TABLE taskbot_app.recovery_job DROP CONSTRAINT recovery_job_status_check;
ALTER TABLE taskbot_app.recovery_job ADD CONSTRAINT recovery_job_status_check
    CHECK (status IN ('queued','running','succeeded','refused','check_required'));
COMMIT;
