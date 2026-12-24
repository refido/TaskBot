-- Customers of one operator whose status was "Max kuota reached" in each of three
-- consecutive complete WIB months without a confirmed sale (Database Q16 and Q23).
-- Read-only. A month without a stored row is unknown and always breaks the streak.
WITH recording AS (
    -- The first month that was recorded from its first instant. A stopped recording starts at
    -- infinity, so it has none.
    SELECT operator_table,
           (DATE_TRUNC('month', started_at AT TIME ZONE 'Asia/Jakarta' - INTERVAL '1 microsecond')
               + INTERVAL '1 month') AS first_full_month
    FROM public.taskbot_month_recording
), returned AS (
    SELECT month.customer_number,
           MAX(DATE_TRUNC('month', decision.returned_at AT TIME ZONE 'Asia/Jakarta')) AS month_start
    FROM public.taskbot_customer_returns AS decision
    JOIN public.taskbot_customer_months AS month ON month.entry_id = decision.review_id
    GROUP BY month.customer_number
), limits AS (
    -- The streak belongs to the customer, also after a move to the other operator.
    SELECT DISTINCT month.customer_number, month.month_start
    FROM public.taskbot_customer_months AS month
    JOIN recording USING (operator_table)
    JOIN {operator_table} AS customer ON customer."NIK" = month.customer_number
    LEFT JOIN returned USING (customer_number)
    WHERE month.limit_reached
      AND month.month_start >= recording.first_full_month
      AND month.month_start < DATE_TRUNC('month', %(business_day)s::date::timestamp)
      -- After the owner's return, the count starts at the next full month.
      AND (returned.month_start IS NULL OR month.month_start > returned.month_start)
), candidates AS (
    -- Look for sales only where three limits follow each other.
    SELECT DISTINCT customer_number
    FROM (SELECT customer_number, month_start,
                 LAG(month_start, 2) OVER (PARTITION BY customer_number ORDER BY month_start)
                     AS two_limits_before
          FROM limits) AS trio
    WHERE two_limits_before = month_start - INTERVAL '2 months'
), sales AS (
    -- A sale of any operator counts. A voided sale does not.
    SELECT receipt.nik AS customer_number,
           DATE_TRUNC('month', receipt.event_time AT TIME ZONE 'Asia/Jakarta')::date AS month_start
    FROM public.taskbot_quota_receipts AS receipt
    WHERE receipt.nik IN (SELECT customer_number FROM candidates)
      AND LOWER(BTRIM(receipt.status)) = ANY(%(sale_statuses)s)
      AND NOT EXISTS (SELECT FROM public.taskbot_quota_voids AS void
                      WHERE void.event_id = receipt.event_id)
    UNION
    SELECT customer_number, month_start FROM public.taskbot_customer_months
    WHERE sale_without_receipt AND customer_number IN (SELECT customer_number FROM candidates)
    UNION
    -- The sale times on the customer rows, for a sale that left no other trace.
    SELECT customer."NIK", DATE_TRUNC('month', sold.sold_at)::date
    FROM (SELECT * FROM {operator_table} UNION ALL SELECT * FROM {other_operator_table}) AS customer
    CROSS JOIN LATERAL (VALUES (customer."LAST_TRANSACTION_TIME"),
                               (customer."PREVIOUS_TRANSACTION_TIME")) AS sold (sold_at)
    WHERE customer."NIK" IN (SELECT customer_number FROM candidates) AND sold.sold_at IS NOT NULL
), numbered AS (
    SELECT customer_number, month_start,
           month_start - ROW_NUMBER() OVER (PARTITION BY customer_number ORDER BY month_start)
               * INTERVAL '1 month' AS streak
    FROM limits
    JOIN candidates USING (customer_number)
    WHERE NOT EXISTS (SELECT FROM sales
                      WHERE sales.customer_number = limits.customer_number
                        AND sales.month_start = limits.month_start)
), streaks AS (
    SELECT DISTINCT ON (customer_number) customer_number,
           MIN(month_start) AS first_month, MAX(month_start) AS last_month
    FROM numbered
    GROUP BY customer_number, streak
    HAVING COUNT(*) >= 3
    ORDER BY customer_number, last_month DESC
)
SELECT customer_number, first_month, last_month, ARRAY(
           SELECT MIN(month.entry_id::text)
           FROM public.taskbot_customer_months AS month
           WHERE month.customer_number = streaks.customer_number
             AND month.month_start BETWEEN streaks.first_month AND streaks.last_month
           GROUP BY month.month_start
           ORDER BY month.month_start) AS entry_ids
FROM streaks
ORDER BY customer_number;
