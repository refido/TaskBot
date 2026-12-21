-- psql -X only. See docs/guides/recovery-activation.md for the backup and
-- maintenance window. Without the explicit second step this is read-only.
\set ON_ERROR_STOP on
SET search_path = pg_catalog;
SET lock_timeout = '5s';
SET statement_timeout = '60s';

SELECT current_database() = :'expected_db'
   AND inet_server_addr() = :'expected_address'::inet
   AND inet_server_port() = :'expected_port'::int
   AND NOT pg_is_in_recovery()
   AND current_setting('fsync') = 'on'
   AND current_user = pg_get_userbyid(c.relowner)
   AND :'api_role' <> :'writer_role'
   AND :'api_role' <> current_user
   AND (SELECT count(*) FROM pg_roles
        WHERE rolname IN (:'api_role', :'writer_role') AND rolcanlogin) = 2
   AND has_table_privilege(:'api_role', c.oid, 'SELECT')
   AND has_column_privilege(:'api_role', 'taskbot_app.operator_credential', 'pin_ciphertext', 'INSERT')
   AND NOT has_column_privilege(:'api_role', 'taskbot_app.operator_credential', 'pin_ciphertext', 'SELECT')
   AND has_column_privilege(:'writer_role', 'taskbot_app.operator_credential', 'pin_ciphertext', 'SELECT')
   AND has_column_privilege(:'writer_role', c.oid, 'area', 'UPDATE')
   AND CASE WHEN to_regclass('public.taskbot_quota_receipts') IS NULL THEN
       has_schema_privilege(:'writer_role', 'public', 'CREATE')
   ELSE
       has_table_privilege(:'writer_role', 'public.taskbot_quota_receipts', 'SELECT')
       AND has_table_privilege(:'writer_role', 'public.taskbot_quota_receipts', 'INSERT')
       AND (SELECT relpersistence = 'p' FROM pg_class
            WHERE oid = to_regclass('public.taskbot_quota_receipts'))
   END
   AND NOT EXISTS (SELECT FROM taskbot_app.run WHERE status IN ('queued', 'running'))
   AND NOT EXISTS (SELECT FROM taskbot_app.dedupe_job WHERE status = 'queued')
   AS ready,
   to_regclass('taskbot_app.rekap_hold') IS NOT NULL AS has_007,
   to_regprocedure('taskbot_app.grant_rekap_settlement_access(name,name)') IS NOT NULL AS grant_007,
   to_regclass('taskbot_app.recovery_job') IS NOT NULL AS has_008,
   to_regprocedure('taskbot_app.grant_recovery_access(name,name)') IS NOT NULL AS grant_008
FROM pg_class c WHERE c.oid = 'taskbot_app.run'::regclass
\gset

SELECT :'ready'::boolean
   AND :'has_007' = :'grant_007' AND :'has_008' = :'grant_008'
   AND (:'has_007'::boolean OR NOT :'has_008'::boolean) AS verified
\gset
\if :verified
\else
    DO $$ BEGIN RAISE EXCEPTION 'Stop. Check target, ownership, login grants, fsync, receipt storage, schema and queued work.'; END $$;
\endif
\if :has_008
    DO $$ BEGIN
        IF NOT EXISTS (SELECT FROM pg_index WHERE indrelid = 'taskbot_app.recovery_job'::regclass
                       AND indexrelid = to_regclass('taskbot_app.recovery_pending')
                       AND indisvalid AND indisunique) THEN
            RAISE EXCEPTION 'Stop. Recovery queue index is missing or invalid.';
        END IF;
        IF EXISTS (SELECT FROM taskbot_app.recovery_job WHERE status IN ('queued', 'running')) THEN
            RAISE EXCEPTION 'Stop. Review pending recovery jobs before activation.';
        END IF;
    END $$;
\endif

\echo Preflight OK. Existing objects 007 :has_007 008 :has_008
\if :{?apply_after_backup}
    SELECT :'apply_after_backup' = 'yes' AS apply
    \gset
\else
    \set apply false
\endif
\if :apply
    -- Each numbered migration commits independently. Recheck after any error.
    \if :has_007
    \else
        \ir ../migrations/007-rekap-settlement.sql
    \endif
    \if :has_008
    \else
        \ir ../migrations/008-recovery-actions.sql
    \endif

    BEGIN;
    SELECT taskbot_app.grant_rekap_settlement_access(:'api_role', :'writer_role') IS NOT NULL AS granted_007;
    SELECT taskbot_app.grant_recovery_access(:'api_role', :'writer_role');
    SELECT has_table_privilege(:'api_role', 'taskbot_app.recovery_job', 'SELECT')
       AND NOT has_any_column_privilege(:'api_role', 'taskbot_app.recovery_job', 'UPDATE')
       AND NOT has_column_privilege(:'api_role', 'taskbot_app.recovery_job', 'status', 'INSERT')
       AND NOT has_table_privilege(:'api_role', 'taskbot_app.recovery_job', 'DELETE')
       AND (SELECT bool_and(has_column_privilege(:'api_role', 'taskbot_app.recovery_job', col, 'INSERT'))
            FROM unnest(ARRAY['job_id','event_id','operator_id','action','expected_state','receipt_time']) col)
       AND has_table_privilege(:'writer_role', 'taskbot_app.recovery_job', 'SELECT')
       AND has_column_privilege(:'writer_role', 'taskbot_app.recovery_job', 'status', 'UPDATE')
       AND has_column_privilege(:'writer_role', 'taskbot_app.recovery_job', 'finished_at', 'UPDATE')
       AND has_table_privilege(:'api_role', 'taskbot_app.rekap_hold', 'SELECT')
       AND has_table_privilege(:'writer_role', 'taskbot_app.rekap_hold', 'INSERT')
       AND has_table_privilege(:'writer_role', 'taskbot_app.rekap_hold', 'UPDATE') AS grants_ok
    \gset
    \if :grants_ok
        COMMIT;
        \echo Recovery schema and grants OK.
    \else
        ROLLBACK;
        DO $$ BEGIN RAISE EXCEPTION 'Check existing role privileges. Grants rolled back.'; END $$;
    \endif
\endif
