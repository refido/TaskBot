-- Undo DB3 on the disposable local rehearsal. Preserve unrelated objects.
BEGIN;
SET LOCAL search_path = pg_catalog;

DO $guard$
BEGIN
    IF current_setting('cluster_name') IS DISTINCT FROM 'taskbot_phase1'
        OR current_database() !~ '^taskbot_quota_test_db3_[a-z0-9_]+$'
        OR inet_server_addr() IS DISTINCT FROM '127.0.0.1'::inet
        OR inet_server_port() IS DISTINCT FROM 55432 THEN
        RAISE EXCEPTION 'DB3 requires the local disposable PostgreSQL rehearsal database';
    END IF;
END;
$guard$;

DROP VIEW taskbot_db3."OPERATOR_1", taskbot_db3."OPERATOR_2";
DROP VIEW taskbot_db3.legacy_operator_rows, taskbot_db3.ownership_overlaps;
DROP TABLE taskbot_db3.customer_month, taskbot_db3.customer_assignment;
DROP TABLE taskbot_db3.operator_customer_state;
DROP TABLE taskbot_db3.customer, taskbot_db3.operator;
DROP SCHEMA taskbot_db3 RESTRICT;

COMMIT;
