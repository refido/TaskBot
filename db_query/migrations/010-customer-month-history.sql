-- Run as schema owner. Needs the two operator tables, not 003 to 009.
-- Monthly history for the three-month anomaly rule (Database Q16 and Q23, DEC-097).
-- It records from now on: nothing is copied from older rows, receipts or reports (Q27).
-- The tables hold customer numbers, so they need the same care as the operator tables.
BEGIN;
-- Sales come from the delivery receipts minus the voids. TaskBot creates both tables
-- itself, the voids at the first void. Create a missing one here with the same columns
-- and the application's owner, so that the preview login can be granted access now.
DO $$
DECLARE
    application_owner name;
BEGIN
    SELECT pg_get_userbyid(relowner) INTO STRICT application_owner
    FROM pg_catalog.pg_class WHERE oid = 'public."OPERATOR_1"'::regclass;
    IF to_regclass('public.taskbot_quota_receipts') IS NULL THEN
        CREATE TABLE public.taskbot_quota_receipts (
            event_id uuid PRIMARY KEY, operator_table text NOT NULL,
            nik bigint NOT NULL, event_time timestamptz NOT NULL, status text NOT NULL
        );
        EXECUTE format('ALTER TABLE public.taskbot_quota_receipts OWNER TO %I', application_owner);
    END IF;
    IF to_regclass('public.taskbot_quota_voids') IS NULL THEN
        CREATE TABLE public.taskbot_quota_voids (
            event_id uuid PRIMARY KEY
                REFERENCES public.taskbot_quota_receipts (event_id),
            operator_table text NOT NULL,
            nik bigint NOT NULL,
            voided_at timestamptz NOT NULL DEFAULT now(),
            before_row jsonb NOT NULL,
            after_row jsonb NOT NULL
        );
        EXECUTE format('ALTER TABLE public.taskbot_quota_voids OWNER TO %I', application_owner);
    END IF;
END;
$$;
-- When recording began for each operator table. A month counts only when recording ran
-- from its first instant. Setting started_at to now() starts the count again, and every
-- customer who waits because of this table's months then returns to the queue.
CREATE TABLE public.taskbot_month_recording (
    operator_table text PRIMARY KEY,
    started_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO public.taskbot_month_recording (operator_table)
VALUES ('OPERATOR_1'), ('OPERATOR_2');
-- Two times, no customer data. Every login can see whether someone may wait by now, so a
-- preview login without the rights below is refused only from then on.
GRANT SELECT ON public.taskbot_month_recording TO PUBLIC;
-- One row per customer, WIB month and operator table with something to remember. It has
-- no foreign key to the operator tables: the history survives their maintenance and the
-- yearly report archive.
CREATE TABLE public.taskbot_customer_months (
    customer_number bigint NOT NULL,
    month_start date NOT NULL CHECK (extract(day FROM month_start) = 1),
    operator_table text NOT NULL,
    -- Names a reviewed month without showing the customer number.
    entry_id uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    limit_reached boolean NOT NULL DEFAULT false,
    -- A report synced by hand can bring a sale that has no receipt.
    sale_without_receipt boolean NOT NULL DEFAULT false,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (customer_number, month_start, operator_table),
    CHECK (limit_reached OR sale_without_receipt)
);
-- The owner's decisions, kept indefinitely. review_id is the last month of the streak
-- that the owner reviewed. source is the client's own label, not an identity.
CREATE TABLE public.taskbot_customer_returns (
    review_id uuid PRIMARY KEY REFERENCES public.taskbot_customer_months (entry_id),
    operator_table text NOT NULL,
    first_month date NOT NULL,
    source text NOT NULL CHECK (source IN ('gui', 'api', 'cli')),
    returned_at timestamptz NOT NULL DEFAULT now()
);
-- The preview login only reads, and of a void only that it exists: the rest holds whole
-- customer rows. The API login only adds a decision, and cannot choose its time. The writer
-- records months and never touches a decision. It already owns the receipts and voids,
-- except when this file created them for another owner.
CREATE FUNCTION public.taskbot_grant_month_history(preview_role name, api_role name, writer_role name)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    EXECUTE format('GRANT SELECT ON public.taskbot_month_recording, public.taskbot_customer_months, public.taskbot_customer_returns TO %I', preview_role);
    EXECUTE format('GRANT SELECT (event_id, nik, event_time, status) ON public.taskbot_quota_receipts TO %I', preview_role);
    EXECUTE format('GRANT SELECT (event_id) ON public.taskbot_quota_voids TO %I', preview_role);
    EXECUTE format('GRANT SELECT, INSERT (review_id, operator_table, first_month, source) ON public.taskbot_customer_returns TO %I', api_role);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE (limit_reached, sale_without_receipt) ON public.taskbot_customer_months TO %I', writer_role);
    EXECUTE format('GRANT SELECT, INSERT ON public.taskbot_month_recording, public.taskbot_quota_receipts, public.taskbot_quota_voids TO %I', writer_role);
END;
$$;
REVOKE ALL ON FUNCTION public.taskbot_grant_month_history(name, name, name) FROM PUBLIC;
COMMIT;
