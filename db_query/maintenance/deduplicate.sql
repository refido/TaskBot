---Verify NIK and UPDATED_TIME data types start---
SELECT
    table_name,
    column_name,
    data_type,
    udt_name,
    is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name IN (
      'OPERATOR_1',
      'OPERATOR_2'
  )
  AND column_name IN (
      'NIK',
      'UPDATED_TIME'
  )
ORDER BY
    table_name,
    column_name;
---Verify NIK and UPDATED_TIME data types end---
---Check foreign keys and triggers start---
SELECT
    'FOREIGN_KEY' AS object_type,
    conrelid::regclass::text AS object_table,
    conname AS object_name,
    pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE contype = 'f'
  AND confrelid IN (
      'public."OPERATOR_1"'::regclass,
      'public."OPERATOR_2"'::regclass
  )

UNION ALL

SELECT
    'TRIGGER' AS object_type,
    tgrelid::regclass::text AS object_table,
    tgname AS object_name,
    pg_get_triggerdef(oid) AS definition
FROM pg_trigger
WHERE NOT tgisinternal
  AND tgrelid IN (
      'public."OPERATOR_1"'::regclass,
      'public."OPERATOR_2"'::regclass
  );
---Check foreign keys and triggers end---
---Count duplicates and anomalies start---
WITH combined AS (
    SELECT
        1 AS operator_number,
        "NIK"
    FROM public."OPERATOR_1"

    UNION ALL

    SELECT
        2 AS operator_number,
        "NIK"
    FROM public."OPERATOR_2"
),
nik_counts AS (
    SELECT
        "NIK",

        COUNT(*) FILTER (
            WHERE operator_number = 1
        ) AS op1_count,

        COUNT(*) FILTER (
            WHERE operator_number = 2
        ) AS op2_count

    FROM combined
    GROUP BY "NIK"
)
SELECT
    COUNT(*) FILTER (
        WHERE op1_count > 0
          AND op2_count > 0
    ) AS cross_table_duplicate_niks,

    COUNT(*) FILTER (
        WHERE op1_count = 1
          AND op2_count = 1
    ) AS safe_one_to_one_niks,

    COUNT(*) FILTER (
        WHERE op1_count > 1
    ) AS same_table_duplicate_op1,

    COUNT(*) FILTER (
        WHERE op2_count > 1
    ) AS same_table_duplicate_op2,

    COUNT(*) FILTER (
        WHERE op1_count > 0
          AND op2_count > 0
          AND (
              op1_count > 1
              OR op2_count > 1
          )
    ) AS ambiguous_cross_table_niks

FROM nik_counts;
---Count duplicates and anomalies end---
---Check for identical timestamps start---
SELECT
    a."NIK",
    a."UPDATED_TIME" AS operator_1_updated_time,
    b."UPDATED_TIME" AS operator_2_updated_time

FROM public."OPERATOR_1" a
INNER JOIN public."OPERATOR_2" b
    ON a."NIK" = b."NIK"

WHERE a."UPDATED_TIME" = b."UPDATED_TIME"

ORDER BY a."NIK";
---Check for identical timestamps end---
---Preview keep/delete decisions start---
SELECT
    a."NIK",

    a."UPDATED_TIME" AS operator_1_updated_time,
    b."UPDATED_TIME" AS operator_2_updated_time,

    CASE
        WHEN a."UPDATED_TIME" > b."UPDATED_TIME"
            THEN 'OPERATOR_1'

        WHEN b."UPDATED_TIME" > a."UPDATED_TIME"
            THEN 'OPERATOR_2'

        ELSE 'REVIEW_TIE'
    END AS keep_table,

    CASE
        WHEN a."UPDATED_TIME" > b."UPDATED_TIME"
            THEN 'OPERATOR_2'

        WHEN b."UPDATED_TIME" > a."UPDATED_TIME"
            THEN 'OPERATOR_1'

        ELSE 'DO_NOT_DELETE'
    END AS delete_from_table

FROM public."OPERATOR_1" a
INNER JOIN public."OPERATOR_2" b
    ON a."NIK" = b."NIK"

ORDER BY a."NIK"
LIMIT 100;
---Preview keep/delete decisions end---
---Execute the complete transaction and verification start---
BEGIN;

SET LOCAL lock_timeout = '10s';

-- =====================================================
-- STEP 1: LOCK TABLES
-- =====================================================

LOCK TABLE
    public."OPERATOR_1",
    public."OPERATOR_2"
IN SHARE ROW EXCLUSIVE MODE;


-- =====================================================
-- STEP 2: SAVE ORIGINAL ROW COUNTS
-- =====================================================

CREATE TEMP TABLE taskbot_dedupe_baseline
ON COMMIT DROP AS
SELECT
    (
        SELECT COUNT(*)
        FROM public."OPERATOR_1"
    ) AS op1_before,

    (
        SELECT COUNT(*)
        FROM public."OPERATOR_2"
    ) AS op2_before;


-- =====================================================
-- STEP 3: CREATE DEDUPLICATION PLAN
-- =====================================================

CREATE TEMP TABLE taskbot_dedupe_plan
ON COMMIT DROP AS
SELECT
    a."NIK" AS nik,

    a.tableoid AS op1_tableoid,
    a.ctid AS op1_ctid,
    a."UPDATED_TIME" AS op1_updated_time,

    b.tableoid AS op2_tableoid,
    b.ctid AS op2_ctid,
    b."UPDATED_TIME" AS op2_updated_time,

    CASE
        WHEN a."UPDATED_TIME" > b."UPDATED_TIME"
            THEN 'OPERATOR_1'

        WHEN b."UPDATED_TIME" > a."UPDATED_TIME"
            THEN 'OPERATOR_2'

        ELSE 'TIE'
    END AS keep_table

FROM public."OPERATOR_1" a
INNER JOIN public."OPERATOR_2" b
    ON a."NIK" = b."NIK";


-- =====================================================
-- STEP 4: VALIDATE DELETION PLAN
-- =====================================================

DO $$
DECLARE
    pair_count BIGINT;
BEGIN

    SELECT COUNT(*)
    INTO pair_count
    FROM taskbot_dedupe_plan;

    -- Validate expected duplicate count.

    IF pair_count <> 2 THEN
        RAISE EXCEPTION
            'Expected 2 pairs, found %.',
            pair_count;
    END IF;

    -- Reject duplicates within the same table.

    IF EXISTS (
        SELECT 1
        FROM public."OPERATOR_1"
        GROUP BY "NIK"
        HAVING COUNT(*) > 1
    )
    OR EXISTS (
        SELECT 1
        FROM public."OPERATOR_2"
        GROUP BY "NIK"
        HAVING COUNT(*) > 1
    )
    THEN
        RAISE EXCEPTION
            'Same-table duplicates detected.';
    END IF;

    -- Reject identical timestamps.

    IF EXISTS (
        SELECT 1
        FROM taskbot_dedupe_plan
        WHERE keep_table = 'TIE'
    )
    THEN
        RAISE EXCEPTION
            'Identical timestamps detected.';
    END IF;

END $$;


-- =====================================================
-- STEP 5: CREATE TEMPORARY DELETION AUDIT
-- =====================================================

CREATE TEMP TABLE taskbot_deleted_rows (
    source_table TEXT NOT NULL,
    nik BIGINT NOT NULL,
    updated_time TIMESTAMP WITHOUT TIME ZONE NOT NULL
) ON COMMIT DROP;


-- =====================================================
-- STEP 6: DELETE OLDER RECORDS FROM OPERATOR_1
-- =====================================================

WITH removed AS (
    DELETE FROM public."OPERATOR_1" t
    USING taskbot_dedupe_plan p

    WHERE p.keep_table = 'OPERATOR_2'
      AND t.tableoid = p.op1_tableoid
      AND t.ctid = p.op1_ctid
      AND t."NIK" = p.nik
      AND t."UPDATED_TIME" = p.op1_updated_time

    RETURNING
        t."NIK",
        t."UPDATED_TIME"
)

INSERT INTO taskbot_deleted_rows (
    source_table,
    nik,
    updated_time
)

SELECT
    'OPERATOR_1',
    "NIK",
    "UPDATED_TIME"
FROM removed;


-- =====================================================
-- STEP 7: DELETE OLDER RECORDS FROM OPERATOR_2
-- =====================================================

WITH removed AS (
    DELETE FROM public."OPERATOR_2" t
    USING taskbot_dedupe_plan p

    WHERE p.keep_table = 'OPERATOR_1'
      AND t.tableoid = p.op2_tableoid
      AND t.ctid = p.op2_ctid
      AND t."NIK" = p.nik
      AND t."UPDATED_TIME" = p.op2_updated_time

    RETURNING
        t."NIK",
        t."UPDATED_TIME"
)

INSERT INTO taskbot_deleted_rows (
    source_table,
    nik,
    updated_time
)

SELECT
    'OPERATOR_2',
    "NIK",
    "UPDATED_TIME"
FROM removed;


-- =====================================================
-- STEP 8: AUTOMATED POST-DELETION VERIFICATION
-- =====================================================

DO $$
DECLARE
    expected_op1 BIGINT;
    expected_op2 BIGINT;
    actual_op1 BIGINT;
    actual_op2 BIGINT;
BEGIN

    -- Determine expected deletion counts.

    SELECT
        COUNT(*) FILTER (
            WHERE keep_table = 'OPERATOR_2'
        ),
        COUNT(*) FILTER (
            WHERE keep_table = 'OPERATOR_1'
        )
    INTO expected_op1, expected_op2
    FROM taskbot_dedupe_plan;


    -- Determine actual deletion counts.

    SELECT
        COUNT(*) FILTER (
            WHERE source_table = 'OPERATOR_1'
        ),
        COUNT(*) FILTER (
            WHERE source_table = 'OPERATOR_2'
        )
    INTO actual_op1, actual_op2
    FROM taskbot_deleted_rows;


    -- Verify exact deletion counts.

    IF actual_op1 <> expected_op1
       OR actual_op2 <> expected_op2
       OR actual_op1 + actual_op2 <> 2
    THEN
        RAISE EXCEPTION
            'Deletion counts mismatch.';
    END IF;


    -- Verify table row counts.

    IF (
        SELECT COUNT(*)
        FROM public."OPERATOR_1"
    ) <> (
        SELECT op1_before
        FROM taskbot_dedupe_baseline
    ) - actual_op1

    OR (
        SELECT COUNT(*)
        FROM public."OPERATOR_2"
    ) <> (
        SELECT op2_before
        FROM taskbot_dedupe_baseline
    ) - actual_op2

    THEN
        RAISE EXCEPTION
            'Table row counts mismatch.';
    END IF;


    -- Verify newest records remain unchanged.

    IF EXISTS (
        SELECT 1
        FROM taskbot_dedupe_plan p

        WHERE
            (
                p.keep_table = 'OPERATOR_1'
                AND NOT EXISTS (
                    SELECT 1
                    FROM public."OPERATOR_1" t

                    WHERE t.tableoid = p.op1_tableoid
                      AND t.ctid = p.op1_ctid
                      AND t."NIK" = p.nik
                      AND t."UPDATED_TIME" = p.op1_updated_time
                )
            )

            OR

            (
                p.keep_table = 'OPERATOR_2'
                AND NOT EXISTS (
                    SELECT 1
                    FROM public."OPERATOR_2" t

                    WHERE t.tableoid = p.op2_tableoid
                      AND t.ctid = p.op2_ctid
                      AND t."NIK" = p.nik
                      AND t."UPDATED_TIME" = p.op2_updated_time
                )
            )
    )
    THEN
        RAISE EXCEPTION
            'A newest record is missing.';
    END IF;


    -- Verify no cross-table duplicates remain.

    IF EXISTS (
        SELECT 1
        FROM public."OPERATOR_1" a
        INNER JOIN public."OPERATOR_2" b
            ON a."NIK" = b."NIK"
    )
    THEN
        RAISE EXCEPTION
            'Cross-table duplicates still exist.';
    END IF;


    -- Report successful verification.

    RAISE NOTICE
        'VERIFICATION PASSED: % rows deleted.',
        actual_op1 + actual_op2;

END $$;


-- =====================================================
-- STEP 9: FINAL RESULT SUMMARY (BEFORE COMMIT)
-- =====================================================

SELECT
    (
        SELECT COUNT(*)
        FROM taskbot_dedupe_plan
    ) AS original_duplicates,

    (
        SELECT COUNT(*)
        FROM taskbot_deleted_rows
        WHERE source_table = 'OPERATOR_1'
    ) AS deleted_op1,

    (
        SELECT COUNT(*)
        FROM taskbot_deleted_rows
        WHERE source_table = 'OPERATOR_2'
    ) AS deleted_op2,

    (
        SELECT COUNT(*)
        FROM taskbot_deleted_rows
    ) AS total_deleted,

    (
        SELECT COUNT(*)
        FROM public."OPERATOR_1" a
        INNER JOIN public."OPERATOR_2" b
            ON a."NIK" = b."NIK"
    ) AS remaining_duplicates;
---Execute the complete transaction and verification end---
---Commit on success start---
COMMIT;
---Commit on success end---
---Rollback on failure start---
ROLLBACK;
---Rollback on failure end---
---Verify the committed database state. start---
SELECT
    (
        SELECT COUNT(*)
        FROM public."OPERATOR_1"
    ) AS operator_1_total_rows,

    (
        SELECT COUNT(*)
        FROM public."OPERATOR_2"
    ) AS operator_2_total_rows,

    (
        SELECT COUNT(*)
        FROM public."OPERATOR_1" a
        INNER JOIN public."OPERATOR_2" b
            ON a."NIK" = b."NIK"
    ) AS remaining_cross_table_duplicates;
---Verify the committed database state. end---