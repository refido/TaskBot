-- Stop API and worker first. This deletes the monthly history, which nothing can rebuild:
-- it refuses while a month or a decision is stored. To turn the rule off and keep the
-- history, set started_at in public.taskbot_month_recording to 'infinity' instead.
-- The receipts and voids stay: TaskBot itself uses them.
BEGIN;
LOCK TABLE public.taskbot_customer_months, public.taskbot_customer_returns IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    -- A decision always belongs to a month.
    IF EXISTS (SELECT FROM public.taskbot_customer_months) THEN
        RAISE EXCEPTION 'Monthly customer history exists. Export and empty it first, or stop the rule instead.';
    END IF;
END;
$$;
DROP FUNCTION public.taskbot_grant_month_history(name, name, name);
DROP TABLE public.taskbot_customer_returns;
DROP TABLE public.taskbot_customer_months;
DROP TABLE public.taskbot_month_recording;
COMMIT;
