-- Undo 004 · Removes the operator API schema `taskbot_app` and everything in it:
-- settings, the operator registry, stored credentials, batches and run history (including area and outside sales).
-- "OPERATOR_n" and taskbot_quota_receipts are not touched. Take a backup first.
BEGIN;

DROP SCHEMA taskbot_app CASCADE;

COMMIT;
