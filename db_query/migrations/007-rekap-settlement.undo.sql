-- Undo 007 · Removes the Rekap settlement batch fence. Run as the owner of taskbot_app
-- with the API, worker and CLI stopped. It refuses while any hold or held item exists:
-- dropping them would let an Unverified customer be submitted again.
BEGIN;

LOCK TABLE taskbot_app.batch_item IN ACCESS EXCLUSIVE MODE;
LOCK TABLE taskbot_app.rekap_hold IN ACCESS EXCLUSIVE MODE;

DO $migration$
BEGIN
    IF EXISTS (SELECT 1 FROM taskbot_app.rekap_hold)
        OR EXISTS (
            SELECT 1 FROM taskbot_app.batch_item
            WHERE state = 'held' OR skip_reason = 'rekap_hold'
        )
    THEN
        RAISE EXCEPTION
            'Settle or review every Rekap hold before undoing migration 007.';
    END IF;
END;
$migration$;

DROP FUNCTION taskbot_app.grant_rekap_settlement_access(name, name);
DROP TABLE taskbot_app.rekap_hold;
ALTER TABLE taskbot_app.batch_item DROP CONSTRAINT batch_item_state_check;
ALTER TABLE taskbot_app.batch_item ADD CONSTRAINT batch_item_state_check
    CHECK (state IN ('pending', 'in_run', 'done', 'skipped'));
ALTER TABLE taskbot_app.batch_item DROP CONSTRAINT batch_item_skip_reason_check;
ALTER TABLE taskbot_app.batch_item ADD CONSTRAINT batch_item_skip_reason_check
    CHECK (skip_reason IN (
        'invalid_format', 'empty', 'duplicate_in_batch', 'already_in_database',
        'already_queued'
    ));

COMMIT;
