-- Run as the taskbot_app schema owner after 011. Every try to confirm an action that signs
-- in to the shop (parity plan, step I2): when, for which operator and how it ended. The
-- lock after five wrong passphrases is computed from these rows, so an API restart does not
-- reset it. A row never holds the passphrase, its hash, a token or the text that was typed.
--
-- Then run, with DB_API_USER from .env:
--   SELECT taskbot_app.grant_owner_action_access('<DB_API_USER>');
BEGIN;
CREATE TABLE taskbot_app.owner_action_attempt (
    attempt_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    attempted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    action text NOT NULL CHECK (action IN ('session_export','rekap_capture')),
    -- No foreign key: the audit stays readable after its operator is gone.
    operator_id text NOT NULL CHECK (length(operator_id) BETWEEN 1 AND 64),
    outcome text NOT NULL CHECK (outcome IN
        ('accepted','wrong_passphrase','wrong_text','challenge_expired','challenge_reused',
         'challenge_unknown','challenge_mismatch','locked')),
    -- Who asked: a label that the client chose, and the account that runs the API.
    client_label text NOT NULL CHECK (client_label IN ('gui','api','cli')),
    windows_account text NOT NULL CHECK (length(windows_account) BETWEEN 1 AND 256)
);
CREATE INDEX owner_action_attempt_time ON taskbot_app.owner_action_attempt (attempted_at);
-- The API may add an attempt, but not change one or choose its time. It can only ask to
-- forget the old ones.
CREATE FUNCTION taskbot_app.purge_owner_action_attempts()
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DELETE FROM taskbot_app.owner_action_attempt
    WHERE attempted_at < clock_timestamp() - interval '90 days';
$$;
REVOKE ALL ON FUNCTION taskbot_app.purge_owner_action_attempts() FROM PUBLIC;
CREATE FUNCTION taskbot_app.grant_owner_action_access(api_role name)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF api_role IS NULL OR api_role = CURRENT_USER
       OR pg_has_role(api_role, CURRENT_USER, 'MEMBER') THEN
        RAISE EXCEPTION 'Owner actions require an API login without inherited owner access.';
    END IF;
    EXECUTE format('GRANT SELECT, INSERT (action, operator_id, outcome, client_label, windows_account) ON taskbot_app.owner_action_attempt TO %I', api_role);
    EXECUTE format('GRANT EXECUTE ON FUNCTION taskbot_app.purge_owner_action_attempts() TO %I', api_role);
END;
$$;
REVOKE ALL ON FUNCTION taskbot_app.grant_owner_action_access(name) FROM PUBLIC;
COMMIT;
