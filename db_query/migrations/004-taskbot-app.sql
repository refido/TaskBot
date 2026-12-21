-- 004 · Operator API schema `taskbot_app` (operator API plan, phase A2).
--
-- Holds the runtime settings, the operator registry, encrypted operator credentials,
-- customer batches and queued runs. It does not change "OPERATOR_n",
-- taskbot_quota_receipts or taskbot_db3. Undo: 004-taskbot-app.undo.sql.
-- Grants for the two logins: 004-taskbot-app-grants.sql.
--
-- Rehearse on the local test instance first (Database Q11): backup -> apply -> check ->
-- undo -> check. Run with psql -v ON_ERROR_STOP=1 or as one script in pgAdmin.
BEGIN;

CREATE SCHEMA taskbot_app;

-- Exactly one row. The worker reads it at the start of each run; the API changes it
-- with PUT /v1/settings and an If-Match version, so two edits never overwrite silently.
CREATE TABLE taskbot_app.runtime_setting (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    url_application text NOT NULL CHECK (url_application ~ '^https?://[^[:space:]]+$'),
    headless boolean NOT NULL DEFAULT true,
    mask_nik boolean NOT NULL DEFAULT true,
    max_concurrent_accounts integer CHECK (max_concurrent_accounts > 0),
    customer_update_min_interval_seconds numeric NOT NULL DEFAULT 1.0
        CHECK (customer_update_min_interval_seconds >= 0),
    customer_update_jitter_seconds numeric NOT NULL DEFAULT 0.25
        CHECK (customer_update_jitter_seconds >= 0),
    max_batch_size integer NOT NULL DEFAULT 50000
        CHECK (max_batch_size BETWEEN 1 AND 50000),
    batch_retention_days integer NOT NULL DEFAULT 90 CHECK (batch_retention_days > 0),
    max_attempts smallint NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 10),
    database_queue_enabled boolean NOT NULL DEFAULT false,
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- The placeholder URL from .env.example; scripts/import_env_settings.py or PUT /v1/settings
-- replaces it before the first run.
INSERT INTO taskbot_app.runtime_setting (url_application)
VALUES ('https://your-app.example');

-- Old and new values of each change. Settings hold no secrets.
CREATE TABLE taskbot_app.runtime_setting_history (
    version integer PRIMARY KEY,
    changed_at timestamptz NOT NULL DEFAULT now(),
    changes jsonb NOT NULL
);

CREATE TABLE taskbot_app.operator (
    operator_id text PRIMARY KEY CHECK (operator_id ~ '^[A-Za-z][A-Za-z0-9_-]{0,63}$'),
    -- Written to the "OPERATOR" column (NAMA) of the operator's table.
    display_name text NOT NULL CHECK (btrim(display_name) <> ''),
    -- The operator's quota table; immutable once the operator has a run.
    legacy_table text NOT NULL UNIQUE CHECK (legacy_table ~ '^OPERATOR_[1-9][0-9]{0,5}$'),
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX operator_id_casefold ON taskbot_app.operator (lower(operator_id));

-- Separate table so the API login can write but never read the ciphertext.
CREATE TABLE taskbot_app.operator_credential (
    operator_id text PRIMARY KEY
        REFERENCES taskbot_app.operator ON UPDATE CASCADE ON DELETE CASCADE,
    email_ciphertext bytea NOT NULL,
    pin_ciphertext bytea NOT NULL,
    key_version smallint NOT NULL CHECK (key_version >= 1),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE taskbot_app.customer_batch (
    batch_id uuid PRIMARY KEY,
    operator_id text NOT NULL REFERENCES taskbot_app.operator ON UPDATE CASCADE,
    idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 8 AND 128),
    request_digest bytea NOT NULL,
    status text NOT NULL CHECK (status IN ('open', 'finished', 'expired')),
    total_count integer NOT NULL CHECK (total_count >= 0),
    pending_count integer NOT NULL CHECK (pending_count >= 0),
    -- Counts per state, skip reason and outcome. Never customer numbers.
    counts jsonb NOT NULL DEFAULT '{}'::jsonb,
    submitted_at timestamptz NOT NULL DEFAULT now(),
    last_activity_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (operator_id, idempotency_key)
);

CREATE TABLE taskbot_app.batch_item (
    batch_id uuid NOT NULL REFERENCES taskbot_app.customer_batch ON DELETE CASCADE,
    position integer NOT NULL CHECK (position >= 1),
    -- NULL for an invalid or empty entry: its value is never stored.
    customer_number text CHECK (customer_number ~ '^[0-9]{16}$'),
    state text NOT NULL CHECK (state IN ('pending', 'in_run', 'done', 'skipped')),
    skip_reason text CHECK (skip_reason IN (
        'invalid_format', 'empty', 'duplicate_in_batch', 'already_in_database', 'already_queued'
    )),
    outcome text,
    attempts smallint NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    last_run_id uuid,
    PRIMARY KEY (batch_id, position),
    CHECK ((state = 'skipped') = (skip_reason IS NOT NULL)),
    CHECK (state = 'skipped' OR customer_number IS NOT NULL)
);
-- One customer is queued at most once across all batches.
CREATE UNIQUE INDEX batch_item_queued_once
    ON taskbot_app.batch_item (customer_number) WHERE state IN ('pending', 'in_run');
CREATE INDEX batch_item_pending_order
    ON taskbot_app.batch_item (batch_id, position) WHERE state = 'pending';

CREATE TABLE taskbot_app.run (
    run_id uuid PRIMARY KEY,
    operator_id text NOT NULL REFERENCES taskbot_app.operator ON UPDATE CASCADE,
    source text NOT NULL CHECK (source IN ('batch', 'database_queue')),
    batch_id uuid REFERENCES taskbot_app.customer_batch ON DELETE SET NULL,
    max_items integer CHECK (max_items > 0),
    first_processing_day boolean NOT NULL DEFAULT false,
    idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 8 AND 128),
    request_digest bytea NOT NULL,
    status text NOT NULL CHECK (status IN (
        'queued', 'running', 'completed', 'completed_with_errors', 'failed',
        'needs_review', 'cancelled'
    )),
    status_reason text,
    settings_version integer,
    report_run_id text CHECK (report_run_id ~ '^[0-9]{8}_[0-9]{6}_[0-9a-f]{4}$'),
    execution_status text,
    persistence_status text,
    counts jsonb,
    submitted_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    ended_at timestamptz,
    area text,
    outside_sales jsonb,
    CONSTRAINT run_database_area_check CHECK (
        (area IS NULL OR (source = 'database_queue' AND area IN ('inside', 'outside')))
        AND ((area IS NOT DISTINCT FROM 'outside') = (outside_sales IS NOT NULL))
        AND (outside_sales IS NULL OR (
            jsonb_typeof(outside_sales) = 'object'
            AND outside_sales ?& ARRAY['inside', 'outside', 'closed']
            AND outside_sales - ARRAY['inside', 'outside', 'closed'] = '{}'::jsonb
            AND (outside_sales -> 'inside')::text ~ '^[0-9]+$'
            AND (outside_sales -> 'outside')::text ~ '^[0-9]+$'
            AND jsonb_typeof(outside_sales -> 'closed') = 'boolean'
        ))
    ),
    UNIQUE (operator_id, idempotency_key),
    CHECK ((source = 'batch') = (batch_id IS NOT NULL) OR status <> 'queued')
);
CREATE UNIQUE INDEX run_one_active_per_operator
    ON taskbot_app.run (operator_id) WHERE status = 'running';
CREATE INDEX run_queue_order ON taskbot_app.run (submitted_at) WHERE status = 'queued';

COMMIT;
