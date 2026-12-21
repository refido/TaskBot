-- 007 · Rekap settlement batch fence (P5, used only with TASKBOT_REKAP_SETTLEMENT=1).
--
-- Run as the owner of taskbot_app after 004 (and 005/006 if installed), with the
-- API, worker and CLI stopped. Then, as the same owner:
--   SELECT taskbot_app.grant_rekap_settlement_access('<DB_API_USER>', '<DB_USER>');
--
-- A batch item whose sale stayed Unverified becomes `held`: it is never taken, retried,
-- released or deleted, and its batch stays open. A final settlement keeps the item
-- `held` until P1 acknowledges it (`acknowledged_at`); then the item is `done`. `rekap_hold` records each originally
-- Unverified sale by run and customer, also for database-queue runs, and outlives the
-- batch, so the customer stays out of every later batch. A new batch entry for such a
-- customer is skipped as `rekap_hold`. Only an acknowledged no-sale settlement ends that,
-- unless the customer's status forbids it (DEC-082).
-- With the switch off TaskBot never writes either, and every query behaves as before.
BEGIN;

ALTER TABLE taskbot_app.batch_item DROP CONSTRAINT IF EXISTS batch_item_state_check;
ALTER TABLE taskbot_app.batch_item ADD CONSTRAINT batch_item_state_check
    CHECK (state IN ('pending', 'in_run', 'done', 'skipped', 'held'));
ALTER TABLE taskbot_app.batch_item DROP CONSTRAINT IF EXISTS batch_item_skip_reason_check;
ALTER TABLE taskbot_app.batch_item ADD CONSTRAINT batch_item_skip_reason_check
    CHECK (skip_reason IN (
        'invalid_format', 'empty', 'duplicate_in_batch', 'already_in_database',
        'already_queued', 'rekap_hold'
    ));

CREATE TABLE taskbot_app.rekap_hold (
    run_id uuid NOT NULL,
    -- The same private value batch_item stores; it never leaves the database.
    customer_number text NOT NULL CHECK (customer_number ~ '^[0-9]{16}$'),
    operator_id text NOT NULL,
    -- No foreign key: the hold outlives a finished or expired batch.
    batch_id uuid,
    position integer CHECK (position >= 1),
    -- The quota journal's delivery event, once settlement names it.
    event_id uuid UNIQUE,
    -- P1's verdicts that touch a batch.
    outcome text NOT NULL CHECK (outcome IN ('unverified_hold', 'sold', 'not_sold')),
    -- Set by P1's acknowledge after W2's resolver: the final decision's effect is final
    -- and its batch item is released. A hold is never acknowledged.
    acknowledged_at timestamptz CHECK (
        acknowledged_at IS NULL OR outcome IN ('sold', 'not_sold')
    ),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, customer_number)
);
CREATE INDEX rekap_hold_customer ON taskbot_app.rekap_hold (customer_number);

-- The API reads holds for batch intake and deduplication; the writer records them.
CREATE OR REPLACE FUNCTION taskbot_app.grant_rekap_settlement_access(
    api_role name, writer_role name
)
RETURNS text
LANGUAGE plpgsql
SET search_path = pg_catalog
AS $function$
DECLARE
    role_name name;
BEGIN
    FOREACH role_name IN ARRAY ARRAY[api_role, writer_role] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = role_name) THEN
            RAISE EXCEPTION 'Role "%" does not exist.', role_name;
        END IF;
    END LOOP;
    EXECUTE format('GRANT SELECT ON taskbot_app.rekap_hold TO %I', api_role);
    EXECUTE format(
        'GRANT SELECT, INSERT, UPDATE ON taskbot_app.rekap_hold TO %I', writer_role
    );
    RETURN format('Granted rekap_hold to %s (read) and %s (write).', api_role, writer_role);
END;
$function$;

REVOKE ALL ON TABLE taskbot_app.rekap_hold FROM PUBLIC;
REVOKE ALL ON FUNCTION taskbot_app.grant_rekap_settlement_access(name, name) FROM PUBLIC;

COMMIT;
