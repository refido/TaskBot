-- Archive the audit before rollback. Stop API and worker first.
BEGIN;
DROP FUNCTION taskbot_app.grant_recovery_access(name,name);
DROP TABLE taskbot_app.recovery_job;
COMMIT;
