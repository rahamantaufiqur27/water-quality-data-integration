-- One row per monitoring station, latest metadata wins.
CREATE OR REPLACE TABLE silver.stations AS
SELECT
    site_no,
    agency_cd,
    station_name,
    site_type,
    TRY_CAST(latitude AS DOUBLE)  AS latitude,
    TRY_CAST(longitude AS DOUBLE) AS longitude,
    left(huc_cd, 8)               AS huc8,
    state_fips,
    county_fips
FROM (
    SELECT *, row_number() OVER (PARTITION BY site_no ORDER BY _ingested_at DESC) AS rn
    FROM bronze.usgs_stations
)
WHERE rn = 1
  AND TRY_CAST(latitude AS DOUBLE) IS NOT NULL
  AND TRY_CAST(longitude AS DOUBLE) IS NOT NULL;
