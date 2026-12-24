-- 013 · Configurable wait times (#25, DEC-107). Run as the owner of taskbot_app after 004;
-- independent of 005 to 012. Back up first, then stop the API and the worker.
--
-- Adds four waits to the single settings row, each with today's value, so nothing changes
-- until somebody chooses a longer one. The ranges are the same as in
-- src/shared/wait_times.py. The table rights of 004 cover the new columns, so no grant
-- follows. Versions of TaskBot from before 013 keep working with these columns.
BEGIN;
-- Give up instead of holding every settings read behind an open transaction.
SET LOCAL lock_timeout = '10s';
ALTER TABLE taskbot_app.runtime_setting
    ADD COLUMN wait_puzzle_result_seconds numeric NOT NULL DEFAULT 3.5
        CONSTRAINT runtime_setting_wait_puzzle_result_check
        CHECK (wait_puzzle_result_seconds BETWEEN 3.5 AND 10),
    ADD COLUMN wait_puzzle_image_seconds numeric NOT NULL DEFAULT 5
        CONSTRAINT runtime_setting_wait_puzzle_image_check
        CHECK (wait_puzzle_image_seconds BETWEEN 5 AND 20),
    ADD COLUMN wait_sale_result_seconds numeric NOT NULL DEFAULT 10
        CONSTRAINT runtime_setting_wait_sale_result_check
        CHECK (wait_sale_result_seconds BETWEEN 10 AND 30),
    ADD COLUMN wait_login_stock_seconds numeric NOT NULL DEFAULT 5
        CONSTRAINT runtime_setting_wait_login_stock_check
        CHECK (wait_login_stock_seconds BETWEEN 5 AND 30);
COMMIT;
