-- Public water systems from EPA ECHO, typed, latest record per system.
CREATE OR REPLACE TABLE silver.water_systems AS
SELECT
    pwsid,
    pws_name,
    state_code,
    pws_type_code,
    primary_source_code,
    primary_source_code IN ('SW', 'SWP', 'GU', 'GUP')   AS surface_water_source,
    COALESCE(TRY_CAST(population_served AS BIGINT), 0)  AS population_served,
    activity_code = 'A'                                 AS is_active,
    owner_type_code,
    COALESCE(TRY_CAST(quarters_with_violations AS INTEGER), 0) AS quarters_with_violations,
    lower(serious_violator) = 'yes'                     AS serious_violator,
    lower(health_based_violation) = 'yes'               AS health_based_violation,
    current_violation_flag = '1'                        AS current_violation,
    violation_categories,
    fips_codes
FROM (
    SELECT *, row_number() OVER (PARTITION BY pwsid ORDER BY _ingested_at DESC) AS rn
    FROM bronze.echo_water_systems
)
WHERE rn = 1 AND pwsid IS NOT NULL;

-- A system can serve several counties; one row per (system, county).
CREATE OR REPLACE TABLE silver.water_system_counties AS
SELECT pwsid, trim(fips) AS county_fips
FROM (
    SELECT pwsid, unnest(string_split(fips_codes, ',')) AS fips
    FROM silver.water_systems
    WHERE fips_codes IS NOT NULL
)
WHERE length(trim(fips)) = 5;
