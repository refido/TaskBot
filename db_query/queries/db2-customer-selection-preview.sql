-- Read-only DB2 preview for one operator and area. Bind all runtime inputs.
WITH settings AS (
    SELECT %(business_day)s::date AS business_day,
           DATE_TRUNC('month', %(business_day)s::date::timestamp) AS month_start
), current_state AS (
    SELECT customer."NIK" AS customer_number,
           customer."NAMA_KONSUMER" AS customer_name,
           LEFT(customer."NIK"::text, 6) = %(area_prefix)s AS inside,
           COALESCE(BTRIM(customer."STATUS_CODE_DESCRIPTION"), '') AS status,
           customer."UPDATED_TIME" AS updated_at,
           customer."LAST_TRANSACTION_TIME" AS last_sale_at,
           CASE WHEN customer."UPDATED_TIME" < month_start THEN 0
                ELSE customer."KUOTA" END AS effective_quota,
           EXISTS (
               SELECT 1 FROM {other_operator_table} AS other
               WHERE other."NIK" = customer."NIK"
           ) AS ownership_overlap,
           business_day,
           month_start
    FROM {operator_table} AS customer
    CROSS JOIN settings
), classified AS (
    SELECT *,
           CASE
               WHEN ownership_overlap THEN 'Customer appears under both operators'
               -- Queue rules: src/shared/status_rules.py.
               WHEN status IN (
                   'Registered consumer NIK is invalid',
                   'Consumer not registered',
                   'Consumer is under 17',
                   'Unable to perform transaction',
                   'Consumer cannot transact at this base',
                   'Consumer data needs update',
                   'NIK blocked due to suspected fraud',
                   'Consumer NIK mismatch',
                   'Unusual transaction at another base',
                   'Transaction skipped'
               ) THEN status
               -- Held for the owner's check until the owner changes the row.
               WHEN status = 'NIK parsing failed' THEN 'NIK parsing failed needs owner check'
               WHEN status = 'Unknown skip, needs owner check' THEN status
               -- Three months at the limit without a sale: db_query/queries/customer-anomalies.sql.
               WHEN customer_number = ANY(%(anomalies)s::bigint[]) THEN %(anomaly_reason)s::text
               WHEN updated_at IS NULL THEN 'Missing update time'
               WHEN updated_at >= business_day + 1 OR last_sale_at >= business_day + 1
                   THEN 'Future timestamp needs review'
               WHEN status = 'Sellable stock unavailable' AND updated_at >= business_day
                   THEN 'Stock retry waits until the next day'
               WHEN status = 'Consumer registration request limit reached'
                   AND updated_at >= business_day THEN 'Registration retry waits until the next day'
               WHEN status = 'Max kuota reached' AND updated_at >= month_start
                   THEN 'Maximum quota retry waits until next month'
               WHEN last_sale_at >= business_day OR (updated_at >= business_day AND status <> '')
                   THEN 'Outcome already recorded today'
               WHEN effective_quota > 5 THEN 'Effective quota exceeds 5'
           END AS review_reason,
           CASE
               WHEN status = '' AND last_sale_at IS NULL THEN 0
               WHEN status = 'Sellable stock unavailable' THEN 1
               WHEN status = 'Consumer registration request limit reached' THEN 2
               WHEN status = 'Max kuota reached'
                   AND %(first_processing_day)s
                   AND updated_at >= month_start - INTERVAL '1 month' THEN 3
               ELSE 4
           END AS priority
    FROM current_state
), ranked AS (
    SELECT *,
           ROW_NUMBER() OVER (
               PARTITION BY inside, (review_reason IS NULL)
               ORDER BY priority, updated_at, customer_number
           ) AS candidate_position,
           COUNT(*) FILTER (WHERE inside AND review_reason IS NULL) OVER () AS inside_count
    FROM classified
), offered AS (
    SELECT *,
           CASE
               WHEN review_reason IS NOT NULL THEN review_reason
               WHEN inside THEN NULL
               WHEN inside_count > 0 THEN 'Eligible Lowokwaru customers remain'
               WHEN %(outside_gate)s::text IS NOT NULL THEN %(outside_gate)s::text
               WHEN candidate_position > %(outside_capacity)s THEN 'Outside sale would exceed 50%%'
           END AS reason
    FROM ranked
    WHERE inside = %(inside)s
)
SELECT CASE WHEN reason IS NULL THEN candidate_position END AS position,
       customer_number,
       customer_name,
       COALESCE(
           reason,
           CASE priority
               WHEN 0 THEN 'New customer'
               WHEN 1 THEN 'Stock retry'
               WHEN 2 THEN 'Registration retry'
               WHEN 3 THEN 'Previous month maximum-quota retry'
               ELSE 'Oldest update first'
           END
       ) AS reason
FROM offered
ORDER BY position NULLS LAST, customer_number;
