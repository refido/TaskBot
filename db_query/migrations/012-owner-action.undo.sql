-- Stop the API first and remove TASKBOT_OWNER_ACTION_VERIFIER from .env: without this
-- table every owner action is refused. This drops the audit of the last 90 days, and with
-- it a running lock. Export the rows first when you want to keep them.
BEGIN;
DROP FUNCTION taskbot_app.grant_owner_action_access(name);
DROP FUNCTION taskbot_app.purge_owner_action_attempts();
DROP TABLE taskbot_app.owner_action_attempt;
COMMIT;
