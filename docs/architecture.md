# Architecture

```
 USGS NWIS (continuous sensors)        EPA ECHO (drinking-water systems)
            |                                      |
            v                                      v
   raw JSON archived to disk              CSV as served
            |                                      |
            +------------------+-------------------+
                               v
 bronze   usgs_stations   usgs_readings   echo_water_systems
          text columns, append-only, stamped with source and load time
                               |
                               v
 silver   stations   readings   water_systems   water_system_counties
          typed, UTC, de-duplicated, sentinel values removed
                               |
                 quality control (Python)
                               v
          readings_qc      one flag per reading
          readings_hourly  gap-free hourly grid, fills labelled by method
                               |
                               v
 gold     station_parameter_daily   sensor_health   station_health
          county_summary
                               |
                               v
 export   stations.geojson   sensor_health.csv   county_summary.csv   map.html
```

## Why three layers

**Bronze is never edited.** Agencies revise provisional data, change field
names and retire services. Keeping the response exactly as it arrived means a
later correction to the cleaning rules can be replayed over history without
going back to the agency.

**Silver is where the agencies start to agree.** USGS reports local time with
an offset, uses `-999999` for no data, and identifies places by site number.
EPA identifies systems by PWSID and places by a comma-separated list of county
FIPS codes. Silver puts readings on one UTC clock, turns sentinels into nulls,
and breaks the county lists into rows so the two sources can be joined.

**Gold answers questions.** Each gold table is shaped for one use: a daily
series for trend charts, a per-sensor diagnostic for maintenance crews, a
per-county summary for planners.

## Quality control

Each reading receives one flag (`missing`, `out_of_range`, `spike`,
`flatline`, `ok`). The rules and their thresholds are in
[`config.py`](../src/wqdi/config.py) and [`quality.py`](../src/wqdi/quality.py).

The spike rule compares a reading with a centered rolling median and scales
the difference by a rolling median absolute deviation. Real events are
sustained: a storm raises turbidity for hours, and the median rises with it.
An instrument glitch is isolated, and the median ignores it. The test suite
checks both behaviours.

## Gap filling

Readings that pass QC are reduced to hourly medians on a complete hourly grid.
Interior gaps are filled by one of two methods, by length:

| Gap length | Method | Label |
|---|---|---|
| up to 6 h | linear interpolation | `linear` |
| 6 to 48 h, parameters with a daily cycle | interpolation of the record with its hour-of-day pattern removed, pattern added back | `profile` |
| 6 to 48 h, other parameters | linear interpolation | `linear` |
| over 48 h, or at either end of the record | not filled | `none` |

`value_observed` always holds the measurement and `value_filled` the series
with gaps filled, so an analyst chooses which to use. `wqdi backtest` measures
the error of both methods by hiding hours that were actually measured.

## Sensor health

A sensor (one parameter at one station) is graded from its completeness, its
rate of failed readings, and how long ago it last produced a usable value.
Thresholds live in `config.HEALTH` and are written to `meta.health_thresholds`
on every run, so the grading in any warehouse file can be traced to the
numbers that produced it. The `reasons` column states in words why a sensor
was not graded healthy.

## Moving to a hosted warehouse

DuckDB was chosen so the whole pipeline runs from one command with no
infrastructure. The models are plain SQL files under `src/wqdi/sql/`. The
DuckDB-specific pieces are `GROUP BY ALL`, `arg_max`, `string_split` /
`unnest`, and the `FILTER` clause; each has a direct equivalent in BigQuery,
Snowflake and PostgreSQL.
