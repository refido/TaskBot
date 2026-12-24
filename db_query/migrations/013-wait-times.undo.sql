-- Stop the API and the worker first. Removes the four waits; runs then keep the default
-- waits, and the API refuses a change of one until 013 is applied again. Other settings,
-- their version and the settings history stay, including old changes of the waits.
BEGIN;
SET LOCAL lock_timeout = '10s';
ALTER TABLE taskbot_app.runtime_setting
    DROP COLUMN wait_puzzle_result_seconds,
    DROP COLUMN wait_puzzle_image_seconds,
    DROP COLUMN wait_sale_result_seconds,
    DROP COLUMN wait_login_stock_seconds;
COMMIT;
