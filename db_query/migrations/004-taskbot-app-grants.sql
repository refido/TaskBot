-- 004 grants · Rights of the two logins on `taskbot_app` (operator API plan).
--
-- Plain SQL: runs the same in pgAdmin and psql. After 004-taskbot-app.sql:
--   1. Create the API login once, if it does not exist yet (its password goes into the
--      PostgreSQL passfile, never into .env):
--        CREATE ROLE taskbot_api LOGIN PASSWORD '<choose one>';
--   2. Run this whole file. It creates the function taskbot_app.grant_access.
--   3. Run, with DB_API_USER and DB_USER from .env:
--        SELECT taskbot_app.grant_access('<DB_API_USER>', '<DB_USER>');
--      Run step 3 again whenever a new OPERATOR_n table appears.
--
-- The API login reads and writes settings, operators, batches and runs, writes but never
-- reads credentials, and reads only "NIK" of every OPERATOR_n table (the batch intake
-- check). The writer login (the worker and the import script) also reads credentials.
-- 004-taskbot-app.undo.sql removes the function with the schema.
BEGIN;

CREATE OR REPLACE FUNCTION taskbot_app.grant_access(api_role text, writer_role text)
RETURNS text
LANGUAGE plpgsql
SET search_path = pg_catalog
AS $function$
DECLARE
    role_name text;
    operator_table text;
    operator_tables integer := 0;
BEGIN
    FOREACH role_name IN ARRAY ARRAY[api_role, writer_role] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = role_name) THEN
            RAISE EXCEPTION 'Role "%" does not exist. Create it first (step 1).', role_name;
        END IF;
    END LOOP;
    IF api_role = writer_role THEN
        RAISE EXCEPTION 'DB_API_USER must be a login separate from DB_USER.';
    END IF;

    EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), api_role);
    EXECUTE format('GRANT USAGE ON SCHEMA taskbot_app TO %I, %I', api_role, writer_role);
    EXECUTE format(
        'GRANT SELECT, INSERT, UPDATE ON taskbot_app.runtime_setting, '
        'taskbot_app.runtime_setting_history, taskbot_app.operator, '
        'taskbot_app.customer_batch, taskbot_app.batch_item, taskbot_app.run TO %I, %I',
        api_role, writer_role
    );
    EXECUTE format(
        'GRANT DELETE ON taskbot_app.operator, taskbot_app.customer_batch, '
        'taskbot_app.batch_item TO %I, %I',
        api_role, writer_role
    );
    EXECUTE format(
        'GRANT INSERT, UPDATE, DELETE ON taskbot_app.operator_credential TO %I', api_role
    );
    EXECUTE format(
        'GRANT SELECT (operator_id, key_version, updated_at) '
        'ON taskbot_app.operator_credential TO %I',
        api_role
    );
    EXECUTE format('GRANT SELECT ON taskbot_app.operator_credential TO %I', writer_role);

    EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', api_role);
    FOR operator_table IN
        SELECT tablename FROM pg_tables
        WHERE schemaname = 'public' AND tablename ~ '^OPERATOR_[1-9][0-9]{0,5}$'
    LOOP
        EXECUTE format('GRANT SELECT ("NIK") ON public.%I TO %I', operator_table, api_role);
        operator_tables := operator_tables + 1;
    END LOOP;

    RETURN format(
        'Granted: %s (API) and %s (writer); %s operator tables readable by %s.',
        api_role, writer_role, operator_tables, api_role
    );
END;
$function$;

REVOKE ALL ON FUNCTION taskbot_app.grant_access(text, text) FROM PUBLIC;

COMMIT;
