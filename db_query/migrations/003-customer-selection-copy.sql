-- DB3 shadow schema and copy for the disposable local rehearsal.
BEGIN ISOLATION LEVEL REPEATABLE READ;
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

CREATE SCHEMA taskbot_db3;

CREATE TABLE taskbot_db3.operator (
    operator_id smallint PRIMARY KEY,
    legacy_table text NOT NULL UNIQUE
);

INSERT INTO taskbot_db3.operator (operator_id, legacy_table)
VALUES (1, 'OPERATOR_1'), (2, 'OPERATOR_2');

CREATE TABLE taskbot_db3.customer (
    customer_number bigint PRIMARY KEY
);

CREATE TABLE taskbot_db3.operator_customer_state (
    operator_id smallint REFERENCES taskbot_db3.operator (operator_id),
    customer_number bigint REFERENCES taskbot_db3.customer (customer_number),
    operator_label text NOT NULL DEFAULT '',
    customer_name text NOT NULL DEFAULT '',
    customer_type text NOT NULL DEFAULT '',
    quota integer NOT NULL DEFAULT 0,
    max_quota integer NOT NULL DEFAULT 0,
    conflict boolean NOT NULL DEFAULT false,
    status_code integer NOT NULL DEFAULT 0,
    status_description text NOT NULL DEFAULT '',
    problem text NOT NULL DEFAULT '',
    last_transaction_at timestamp without time zone,
    previous_transaction_at timestamp without time zone,
    updated_at timestamp without time zone NOT NULL
        DEFAULT (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Jakarta'),
    created_at timestamp without time zone NOT NULL
        DEFAULT (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Jakarta'),
    PRIMARY KEY (operator_id, customer_number)
);

CREATE TABLE taskbot_db3.customer_assignment (
    customer_number bigint PRIMARY KEY,
    operator_id smallint NOT NULL,
    FOREIGN KEY (operator_id, customer_number)
        REFERENCES taskbot_db3.operator_customer_state (operator_id, customer_number)
);

CREATE TABLE taskbot_db3.customer_month (
    operator_id smallint,
    customer_number bigint,
    month_start_wib date CHECK (isfinite(month_start_wib) AND EXTRACT(DAY FROM month_start_wib) = 1),
    max_quota_hit boolean NOT NULL DEFAULT false,
    confirmed_sales integer NOT NULL DEFAULT 0 CHECK (confirmed_sales >= 0),
    PRIMARY KEY (operator_id, customer_number, month_start_wib),
    FOREIGN KEY (operator_id, customer_number)
        REFERENCES taskbot_db3.operator_customer_state (operator_id, customer_number)
);

INSERT INTO taskbot_db3.customer (customer_number)
SELECT "NIK" FROM public."OPERATOR_1"
UNION
SELECT "NIK" FROM public."OPERATOR_2";

INSERT INTO taskbot_db3.operator_customer_state (
    operator_id, customer_number, operator_label, customer_name, customer_type,
    quota, max_quota, conflict, status_code, status_description, problem,
    last_transaction_at, previous_transaction_at, updated_at, created_at
)
SELECT 1, "NIK", "OPERATOR", "NAMA_KONSUMER", "JENIS_PENGGUNA",
       "KUOTA", "MAX_KUOTA", "CONFLICT", "STATUS_CODE", "STATUS_CODE_DESCRIPTION", "PROBLEM",
       "LAST_TRANSACTION_TIME", "PREVIOUS_TRANSACTION_TIME", "UPDATED_TIME", "CREATED_TIME"
FROM public."OPERATOR_1"
UNION ALL
SELECT 2, "NIK", "OPERATOR", "NAMA_KONSUMER", "JENIS_PENGGUNA",
       "KUOTA", "MAX_KUOTA", "CONFLICT", "STATUS_CODE", "STATUS_CODE_DESCRIPTION", "PROBLEM",
       "LAST_TRANSACTION_TIME", "PREVIOUS_TRANSACTION_TIME", "UPDATED_TIME", "CREATED_TIME"
FROM public."OPERATOR_2";

INSERT INTO taskbot_db3.customer_assignment (customer_number, operator_id)
SELECT customer_number, MIN(operator_id)
FROM taskbot_db3.operator_customer_state
GROUP BY customer_number
HAVING COUNT(*) = 1;

CREATE VIEW taskbot_db3.ownership_overlaps AS
SELECT customer_number, COUNT(*) AS operator_count
FROM taskbot_db3.operator_customer_state
GROUP BY customer_number
HAVING COUNT(*) > 1;

-- The adapter uses the order in the exported 14-column schema.
CREATE VIEW taskbot_db3.legacy_operator_rows AS
SELECT operator_id,
       customer_number AS "NIK",
       operator_label AS "OPERATOR",
       quota AS "KUOTA",
       max_quota AS "MAX_KUOTA",
       conflict AS "CONFLICT",
       problem AS "PROBLEM",
       updated_at AS "UPDATED_TIME",
       created_at AS "CREATED_TIME",
       customer_name AS "NAMA_KONSUMER",
       status_code AS "STATUS_CODE",
       status_description AS "STATUS_CODE_DESCRIPTION",
       last_transaction_at AS "LAST_TRANSACTION_TIME",
       previous_transaction_at AS "PREVIOUS_TRANSACTION_TIME",
       customer_type AS "JENIS_PENGGUNA"
FROM taskbot_db3.operator_customer_state;

CREATE VIEW taskbot_db3."OPERATOR_1" AS
SELECT "NIK", "OPERATOR", "KUOTA", "MAX_KUOTA", "CONFLICT", "PROBLEM", "UPDATED_TIME",
       "CREATED_TIME", "NAMA_KONSUMER", "STATUS_CODE", "STATUS_CODE_DESCRIPTION",
       "LAST_TRANSACTION_TIME", "PREVIOUS_TRANSACTION_TIME", "JENIS_PENGGUNA"
FROM taskbot_db3.legacy_operator_rows
WHERE operator_id = 1;

CREATE VIEW taskbot_db3."OPERATOR_2" AS
SELECT "NIK", "OPERATOR", "KUOTA", "MAX_KUOTA", "CONFLICT", "PROBLEM", "UPDATED_TIME",
       "CREATED_TIME", "NAMA_KONSUMER", "STATUS_CODE", "STATUS_CODE_DESCRIPTION",
       "LAST_TRANSACTION_TIME", "PREVIOUS_TRANSACTION_TIME", "JENIS_PENGGUNA"
FROM taskbot_db3.legacy_operator_rows
WHERE operator_id = 2;

COMMIT;
