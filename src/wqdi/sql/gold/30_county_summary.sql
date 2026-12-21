-- Cross-agency view by county: who drinks the water (EPA) next to how well the
-- source water is being observed (USGS). Counties with drinking-water systems
-- and no working sensor are the monitoring gaps.
CREATE OR REPLACE TABLE gold.county_summary AS
WITH systems AS (
    SELECT c.county_fips,
           count(*)                                                AS active_systems,
           count(*) FILTER (WHERE w.pws_type_code = 'CWS')         AS community_systems,
           sum(w.population_served)                                AS population_served,
           count(*) FILTER (WHERE w.surface_water_source)          AS surface_water_systems,
           sum(w.population_served) FILTER (WHERE w.surface_water_source) AS surface_water_population,
           count(*) FILTER (WHERE w.health_based_violation)        AS systems_health_violation,
           count(*) FILTER (WHERE w.serious_violator)              AS systems_serious_violator
    FROM silver.water_system_counties c
    JOIN silver.water_systems w USING (pwsid)
    WHERE w.is_active
    GROUP BY c.county_fips
),
sensors AS (
    SELECT county_fips,
           count(*) FILTER (WHERE status <> 'no_data') AS stations,
           sum(sensors)                                AS sensors,
           sum(sensors_faulty)                         AS sensors_faulty,
           sum(sensors_degraded)                       AS sensors_degraded,
           count(*) FILTER (WHERE status = 'healthy')  AS stations_healthy
    FROM gold.station_health
    GROUP BY county_fips
)
SELECT
    COALESCE(sy.county_fips, se.county_fips)   AS county_fips,
    COALESCE(sy.active_systems, 0)             AS active_systems,
    COALESCE(sy.community_systems, 0)          AS community_systems,
    COALESCE(sy.population_served, 0)          AS population_served,
    COALESCE(sy.surface_water_systems, 0)      AS surface_water_systems,
    COALESCE(sy.surface_water_population, 0)   AS surface_water_population,
    COALESCE(sy.systems_health_violation, 0)   AS systems_health_violation,
    COALESCE(sy.systems_serious_violator, 0)   AS systems_serious_violator,
    COALESCE(se.stations, 0)                   AS stations,
    COALESCE(se.sensors, 0)                    AS sensors,
    COALESCE(se.sensors_faulty, 0)             AS sensors_faulty,
    COALESCE(se.sensors_degraded, 0)           AS sensors_degraded,
    COALESCE(se.stations_healthy, 0)           AS stations_healthy,
    COALESCE(sy.surface_water_systems, 0) > 0
        AND COALESCE(se.stations_healthy, 0) = 0 AS monitoring_gap
FROM systems sy
FULL OUTER JOIN sensors se USING (county_fips);
