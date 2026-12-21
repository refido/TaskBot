-- Run as the taskbot_app schema owner. Configure the two existing API logins below.
BEGIN;

CREATE TABLE taskbot_app.dedupe_plan (
    plan_id uuid PRIMARY KEY,
    request_key bytea NOT NULL UNIQUE,
    request_digest bytea NOT NULL,
    destination jsonb,
    rule_version integer NOT NULL CHECK (rule_version > 0),
    baseline jsonb,
    selected jsonb,
    summary jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL DEFAULT (clock_timestamp() + interval '10 minutes'),
    CHECK (
        (destination IS NULL AND baseline IS NULL AND selected IS NULL)
        OR (destination IS NOT NULL AND baseline IS NOT NULL AND selected IS NOT NULL
            AND jsonb_array_length(selected) BETWEEN 1 AND 100)
    )
);

CREATE TABLE taskbot_app.dedupe_job (
    job_id uuid PRIMARY KEY,
    plan_id uuid NOT NULL UNIQUE REFERENCES taskbot_app.dedupe_plan,
    request_key bytea NOT NULL UNIQUE,
    request_digest bytea NOT NULL,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'succeeded', 'refused', 'cancelled')),
    result jsonb,
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    admission_wait_polls integer NOT NULL DEFAULT 0 CHECK (admission_wait_polls >= 0),
    CHECK (
        (status = 'queued' AND finished_at IS NULL AND result IS NULL)
        OR (status <> 'queued' AND finished_at IS NOT NULL AND result IS NOT NULL)
    )
);

CREATE INDEX dedupe_job_queue ON taskbot_app.dedupe_job (queued_at, job_id)
    WHERE status = 'queued';

CREATE TABLE taskbot_app.dedupe_archive (
    job_id uuid NOT NULL REFERENCES taskbot_app.dedupe_job,
    plan_id uuid NOT NULL REFERENCES taskbot_app.dedupe_plan,
    source_table text NOT NULL CHECK (source_table IN ('OPERATOR_1', 'OPERATOR_2')),
    customer_number bigint NOT NULL,
    approval jsonb NOT NULL,
    row_data jsonb NOT NULL,
    archived_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    restored_at timestamptz,
    PRIMARY KEY (job_id, source_table, customer_number)
);

CREATE FUNCTION taskbot_app.cancel_dedupe_job(requested_job uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    UPDATE taskbot_app.dedupe_job
    SET status = 'cancelled', result = '{"code": "cancelled_by_owner"}',
        finished_at = clock_timestamp()
    WHERE job_id = requested_job AND status = 'queued';
    RETURN FOUND;
END;
$$;

CREATE FUNCTION taskbot_app.purge_deduplication_plans()
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    -- Serialize with confirmation even when the procedure is called directly.
    IF NOT pg_try_advisory_xact_lock(hashtext('taskbot_app.operator_maintenance'), 2) THEN
        RETURN;
    END IF;
    DELETE FROM taskbot_app.dedupe_plan
    WHERE plan_id IN (
        SELECT p.plan_id FROM taskbot_app.dedupe_plan AS p
        WHERE p.expires_at <= clock_timestamp()
          AND NOT EXISTS (SELECT FROM taskbot_app.dedupe_job AS j WHERE j.plan_id = p.plan_id)
        ORDER BY p.expires_at LIMIT 200
    );
    UPDATE taskbot_app.dedupe_plan
    SET destination = NULL, baseline = NULL, selected = NULL
    WHERE plan_id IN (
        SELECT p.plan_id FROM taskbot_app.dedupe_plan AS p
        JOIN taskbot_app.dedupe_job AS j USING (plan_id)
        WHERE p.selected IS NOT NULL AND j.finished_at <= clock_timestamp() - interval '30 days'
        ORDER BY j.finished_at LIMIT 200
    );
END;
$$;

CREATE FUNCTION taskbot_app.grant_deduplication_access(api_role name, writer_role name)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF api_role IS NULL OR writer_role IS NULL OR api_role = writer_role
       OR api_role = CURRENT_USER OR pg_has_role(api_role, CURRENT_USER, 'MEMBER')
       OR pg_has_role(api_role, writer_role, 'MEMBER') THEN
        RAISE EXCEPTION 'Deduplication requires separate logins without inherited writer or owner access.';
    END IF;
    EXECUTE format('GRANT SELECT, INSERT ON taskbot_app.dedupe_plan, taskbot_app.dedupe_job TO %I', api_role);
    EXECUTE format('GRANT SELECT ON taskbot_app.dedupe_plan, taskbot_app.dedupe_job TO %I', writer_role);
    EXECUTE format('GRANT UPDATE (status, result, finished_at, admission_wait_polls) ON taskbot_app.dedupe_job TO %I', writer_role);
    EXECUTE format('GRANT INSERT ON taskbot_app.dedupe_archive TO %I', writer_role);
    EXECUTE format('GRANT EXECUTE ON FUNCTION taskbot_app.cancel_dedupe_job(uuid) TO %I', api_role);
    EXECUTE format('GRANT EXECUTE ON FUNCTION taskbot_app.purge_deduplication_plans() TO %I', writer_role);
END;
$$;

-- Call in an owner-controlled maintenance window with the API worker and CLI stopped.
CREATE FUNCTION taskbot_app.restore_dedupe_row(
    requested_job uuid, requested_table text, requested_pair text
) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog AS $$
DECLARE
    archived jsonb;
    archived_number bigint;
    inserted integer;
    archived_only text[];
    table_only text[];
BEGIN
    IF requested_table NOT IN ('OPERATOR_1', 'OPERATOR_2') OR requested_table IS NULL THEN
        RAISE EXCEPTION 'Unsupported restore target.';
    END IF;
    PERFORM set_config('lock_timeout', '10s', true);
    LOCK TABLE public."OPERATOR_1", public."OPERATOR_2" IN SHARE ROW EXCLUSIVE MODE;
    SELECT row_data, customer_number INTO archived, archived_number
    FROM taskbot_app.dedupe_archive
    WHERE (job_id, source_table) = (requested_job, requested_table)
      AND approval->>'pair_id' = requested_pair
      AND restored_at IS NULL
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'No unrestored archive row matches the request.';
    END IF;
    WITH archived_columns AS (
        SELECT jsonb_object_keys(archived) AS col
    ), current_columns AS (
        SELECT attname::text AS col FROM pg_catalog.pg_attribute
        WHERE attrelid = format('public.%I', requested_table)::regclass
          AND attnum > 0 AND NOT attisdropped
    )
    SELECT array_agg(a.col ORDER BY a.col) FILTER (WHERE c.col IS NULL),
           array_agg(c.col ORDER BY c.col) FILTER (WHERE a.col IS NULL)
    INTO archived_only, table_only
    FROM archived_columns AS a FULL JOIN current_columns AS c ON a.col = c.col;
    IF archived_only IS NOT NULL OR table_only IS NOT NULL THEN
        RAISE EXCEPTION 'Restore column mismatch. Archive only: %. Table only: %.',
            coalesce(archived_only::text, '{}'), coalesce(table_only::text, '{}');
    END IF;
    EXECUTE format(
        'INSERT INTO public.%1$I SELECT (jsonb_populate_record(NULL::public.%1$I, $1)).* '
        'ON CONFLICT ("NIK") DO NOTHING', requested_table
    ) USING archived;
    GET DIAGNOSTICS inserted = ROW_COUNT;
    IF inserted <> 1 THEN
        RAISE EXCEPTION 'The target row already exists.';
    END IF;
    UPDATE taskbot_app.dedupe_archive SET restored_at = clock_timestamp()
    WHERE (job_id, source_table, customer_number) =
          (requested_job, requested_table, archived_number);
END;
$$;

REVOKE ALL ON TABLE taskbot_app.dedupe_archive FROM PUBLIC;
REVOKE ALL ON FUNCTION taskbot_app.cancel_dedupe_job(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION taskbot_app.purge_deduplication_plans() FROM PUBLIC;
REVOKE ALL ON FUNCTION taskbot_app.grant_deduplication_access(name, name) FROM PUBLIC;
REVOKE ALL ON FUNCTION taskbot_app.restore_dedupe_row(uuid, text, text) FROM PUBLIC;
COMMIT;

-- Then run as schema owner:
-- SELECT taskbot_app.grant_deduplication_access('<DB_API_USER>', '<DB_USER>');
