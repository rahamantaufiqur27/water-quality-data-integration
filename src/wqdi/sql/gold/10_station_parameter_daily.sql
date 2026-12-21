-- Daily statistics per station and parameter, with how much of each day was
-- measured and how much was gap-filled.
CREATE OR REPLACE TABLE gold.station_parameter_daily AS
SELECT
    site_no,
    parameter_cd,
    CAST(hour AS DATE)                               AS day,
    avg(value_filled)                                AS mean_value,
    min(value_filled)                                AS min_value,
    max(value_filled)                                AS max_value,
    count(value_observed)                            AS hours_observed,
    count(*) FILTER (WHERE fill_method NOT IN ('observed', 'none')) AS hours_imputed,
    count(*) FILTER (WHERE fill_method = 'none')     AS hours_missing
FROM silver.readings_hourly
GROUP BY ALL;
