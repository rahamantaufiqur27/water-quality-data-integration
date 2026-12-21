-- Typed sensor readings on a UTC clock.
-- Re-ingested batches and co-located sensors reporting the same parameter at
-- the same instant collapse to one row (median of the reported values).
-- The agency's no-data sentinel becomes NULL so that a missing reading stays
-- visible as a row rather than disappearing.
CREATE OR REPLACE TABLE silver.readings AS
SELECT
    site_no,
    parameter_cd,
    CAST(CAST(observed_at AS TIMESTAMPTZ) AS TIMESTAMP) AS observed_at,
    median(
        CASE
            WHEN TRY_CAST(value_raw AS DOUBLE) = TRY_CAST(no_data_value AS DOUBLE) THEN NULL
            ELSE TRY_CAST(value_raw AS DOUBLE)
        END
    ) AS value,
    any_value(unit) AS unit,
    bool_or(contains(qualifiers, 'P')) AS provisional
FROM bronze.usgs_readings
GROUP BY ALL;
