-- Sensor-level diagnostics: one row per (station, parameter).
-- A sensor is graded on how complete its record is, how often its readings
-- fail quality control, and whether it is still reporting.
CREATE OR REPLACE TABLE gold.sensor_health AS
WITH win AS (
    SELECT min(hour) AS first_hour, max(hour) AS last_hour,
           date_diff('hour', min(hour), max(hour)) + 1 AS expected_hours
    FROM silver.readings_hourly
),
hourly AS (
    SELECT site_no, parameter_cd,
           count(value_observed) AS hours_observed,
           max(hour) FILTER (WHERE value_observed IS NOT NULL) AS last_good_hour
    FROM silver.readings_hourly
    GROUP BY ALL
),
flags AS (
    SELECT site_no, parameter_cd,
           count(*) AS readings,
           avg(CASE WHEN qc_flag = 'missing' THEN 1.0 ELSE 0 END)      AS missing_rate,
           avg(CASE WHEN qc_flag = 'out_of_range' THEN 1.0 ELSE 0 END) AS out_of_range_rate,
           avg(CASE WHEN qc_flag = 'spike' THEN 1.0 ELSE 0 END)        AS spike_rate,
           avg(CASE WHEN qc_flag = 'flatline' THEN 1.0 ELSE 0 END)     AS flatline_rate
    FROM silver.readings_qc
    GROUP BY ALL
),
scored AS (
    SELECT f.*,
           COALESCE(h.hours_observed, 0) * 1.0 / w.expected_hours AS completeness,
           h.last_good_hour,
           date_diff('hour', h.last_good_hour, w.last_hour)       AS hours_since_good
    FROM flags f
    LEFT JOIN hourly h USING (site_no, parameter_cd)
    CROSS JOIN win w
)
SELECT s.*,
    CASE
        WHEN s.last_good_hour IS NULL
          OR s.completeness < t.faulty_completeness
          OR s.out_of_range_rate > t.faulty_out_of_range_rate
          OR s.hours_since_good > t.stale_hours THEN 'faulty'
        WHEN s.completeness < t.degraded_completeness
          OR s.spike_rate > t.degraded_spike_rate
          OR s.flatline_rate > t.degraded_flatline_rate THEN 'degraded'
        ELSE 'healthy'
    END AS status,
    concat_ws('; ',
        CASE WHEN s.last_good_hour IS NULL THEN 'no usable readings' END,
        CASE WHEN s.hours_since_good > t.stale_hours THEN 'stopped reporting' END,
        CASE WHEN s.completeness < t.degraded_completeness THEN 'incomplete record' END,
        CASE WHEN s.out_of_range_rate > t.faulty_out_of_range_rate THEN 'implausible values' END,
        CASE WHEN s.spike_rate > t.degraded_spike_rate THEN 'frequent spikes' END,
        CASE WHEN s.flatline_rate > t.degraded_flatline_rate THEN 'flatlined' END
    ) AS reasons
FROM scored s
CROSS JOIN meta.health_thresholds t;

-- Station roll-up: a station is as healthy as its worst sensor.
-- A station the agency lists for these parameters that returned no readings
-- at all in the window is kept, with status 'no_data', rather than dropped.
CREATE OR REPLACE TABLE gold.station_health AS
SELECT
    st.site_no,
    st.station_name,
    st.site_type,
    st.latitude,
    st.longitude,
    st.huc8,
    st.county_fips,
    count(h.parameter_cd)                           AS sensors,
    count(*) FILTER (WHERE h.status = 'faulty')     AS sensors_faulty,
    count(*) FILTER (WHERE h.status = 'degraded')   AS sensors_degraded,
    min(h.completeness)                             AS worst_completeness,
    CASE
        WHEN count(h.parameter_cd) = 0 THEN 'no_data'
        WHEN count(*) FILTER (WHERE h.status = 'faulty') > 0 THEN 'faulty'
        WHEN count(*) FILTER (WHERE h.status = 'degraded') > 0 THEN 'degraded'
        ELSE 'healthy'
    END AS status
FROM silver.stations st
LEFT JOIN gold.sensor_health h USING (site_no)
GROUP BY ALL;
