# Methods

This note describes what each step of the pipeline computes, as implemented in
`src/wqdi/`. The layer layout is in [architecture.md](architecture.md); results
from a live run are in the README. Paths below are relative to `src/wqdi/`.

## 1. Extraction and cleaning

- `extract/http.py`, `get`: connection errors and HTTP 429 or 5xx responses are
  retried, up to `retries=5` attempts, waiting `backoff * attempt` seconds
  (`backoff=4.0`).
- `Warehouse.load_bronze` (`warehouse.py`) stores every column as text and adds
  `_source` and `_ingested_at`.
- `sql/silver/10_stations.sql`: latest row per `site_no`. Rows whose latitude or
  longitude is not numeric are dropped.
- `sql/silver/20_readings.sql`: timestamps are converted to UTC. A raw value
  equal to the agency's no-data value becomes NULL and the row is kept. Rows
  sharing station, parameter and instant, including co-located sensors,
  collapse to the median of their values.
- `sql/silver/30_water_systems.sql`: latest row per `pwsid`.
  `surface_water_source` is true for primary source codes `SW`, `SWP`, `GU`,
  `GUP`; `is_active` is true for activity code `A`. The FIPS list is split into
  one row per system and county, keeping entries of exactly 5 characters.

## 2. Quality flags

`quality.py`, `flag_readings` gives each reading one flag. Let `x_i` be reading
`i` of one sensor (one parameter at one station), ordered by time. Tests are
applied in this order and the first that matches wins:

1. `missing`: `x_i` is NULL.
2. `out_of_range`: `x_i < valid_min` or `x_i > valid_max`.
3. `spike`: `d_i > max(SPIKE_K * 1.4826 * MAD_i, spike_floor)`, where
   `m_i` is the median of the in-range values in a centered window of
   `SPIKE_WINDOW` readings (at least 3 values), `d_i = |x_i - m_i|`, and
   `MAD_i` is the median of `d` in a centered window of `4 * SPIKE_WINDOW + 1`
   readings (at least 5 values; taken as 0 when unavailable).
4. `flatline`: `x_i` belongs to a run of identical consecutive values whose
   first and last timestamps are at least `flatline_hours` apart. A missing
   reading ends a run. Sites listed in `flatline_exempt_sites` are skipped;
   `pipeline.transform` passes the sites whose type starts with `GW` or `SP`.
5. `ok`: none of the above.

`SPIKE_K = 8.0` and `SPIKE_WINDOW = 9` are constants in `config.py`. The factor
1.4826 is a literal in `flag_readings`. Per-parameter limits are the
`PARAMETERS` table in `config.py`:

| Code | Name | Unit | valid_min | valid_max | spike_floor | flatline_hours | diurnal |
|---|---|---|---|---|---|---|---|
| 00010 | water_temperature | degC | -1.0 | 45.0 | 1.0 | 48 | yes |
| 00095 | specific_conductance | uS/cm | 0.0 | 100000.0 | 25.0 | 24 | no |
| 00300 | dissolved_oxygen | mg/L | 0.0 | 25.0 | 1.0 | 24 | yes |
| 00400 | ph | std units | 2.0 | 12.0 | 0.5 | 72 | yes |
| 63680 | turbidity | FNU | 0.0 | 4000.0 | 10.0 | 24 | no |

A code missing from the table gets no range limits, a spike floor of 0 and a
flatline limit of 24 hours. Only readings flagged `ok` or `flatline`
(`quality.USABLE_FLAGS`) are used downstream.

## 3. Hourly series and gap filling

`impute.py`, `to_hourly`: usable readings are reduced to an hourly median
(`value_observed`) and count (`n_obs`). Every sensor is placed on one hourly
grid running from the earliest to the latest hour in the whole table.

`fill_series` fills one sensor's hourly series `y_t` with hour of day `h_t`:

- Linear estimate: `L_t`, linear interpolation of `y` over the hour index.
- Daily profile (`diurnal_profile`): `p(h) = median(y_t : h_t = h) - median(y)`,
  set to 0 for an hour of day with fewer than 2 observed values.
- Profile estimate: `S_t = I_t + p(h_t)`, where `I_t` is the linear
  interpolation of `y_t - p(h_t)`.

Only interior gaps are filled; a gap touching either end of the series is left
empty, as is a series with fewer than 2 observed hours. For a gap of `g` hours:

| Condition | Value used | `fill_method` |
|---|---|---|
| `g <= MAX_LINEAR_GAP_HOURS` (6) | `L_t` | `linear` |
| `6 < g <= MAX_PROFILE_GAP_HOURS` (48), parameter is diurnal | `S_t` | `profile` |
| `6 < g <= 48`, parameter is not diurnal | `L_t` | `linear` |
| `g > 48` | none | `none` |

Both limits are constants in `config.py`. `impute.impute` applies the diurnal
switch and treats codes not in `PARAMETERS` as non-diurnal.

## 4. Backtest

`impute.backtest` hides measured hours and re-estimates them. For each sensor
and each gap length `g` in `gap_hours` (default `(3, 6, 12, 24)`), it finds
every window of `g + 2` consecutive observed hours, draws up to `trials`
(default 3) window starts without replacement (`seed` default 0), blanks the
inner `g` hours, and fills them with each method forced in turn. The error of
one window is `mean(|estimate_t - y_t|)` over the hidden hours. `mae` is the
mean of the window errors per parameter, gap length and method; `n` is the
number of windows. A series shorter than `g + 2 + 48` hours is skipped. The
profile is recomputed from the masked series.

## 5. Health grades and summary tables

`sql/gold/20_sensor_health.sql` grades each sensor with the thresholds in
`config.HEALTH`, which `Warehouse._write_thresholds` copies to
`meta.health_thresholds`.

- `completeness = hours_observed / expected_hours`, where `expected_hours`
  counts the hours from the first to the last hour of the hourly table.
- `out_of_range_rate`, `spike_rate`, `flatline_rate`: share of the sensor's
  readings carrying that flag.
- `hours_since_good`: hours from the sensor's last observed hour to the last
  hour of the table, not to the current time.

| Status | Rule (any condition) |
|---|---|
| `faulty` | no observed hour; `completeness < 0.50`; `out_of_range_rate > 0.05`; `hours_since_good > 24` |
| `degraded` | not faulty, and `completeness < 0.90`; `spike_rate > 0.01`; `flatline_rate > 0.20` |
| `healthy` | otherwise |

A station takes the status of its worst sensor; one with no sensor rows is
`no_data`. `sql/gold/10_station_parameter_daily.sql` gives the daily mean,
minimum and maximum of `value_filled`, with counts of observed, imputed and
unfilled hours. `sql/gold/30_county_summary.sql` joins active water systems to
stations by county FIPS code; `monitoring_gap` is true when a county has at
least one active surface-water system and no station graded `healthy`.

## 6. Assumptions and known failure modes

- The range limits are gross plausibility bounds, not regulatory criteria or
  station climatology. Out-of-range readings are treated as instrument problems.
- Spike windows count readings, not elapsed time, so the time they span depends
  on the sampling interval. A sustained step change is not flagged. Where the
  local MAD is 0, the threshold reduces to `spike_floor`.
- `flatline` is advisory: the value is kept and only the health grade uses the
  flag. A stable water body can trigger it without a fault.
- The hourly grid and `expected_hours` are shared by all sensors. A sensor that
  starts late or stops early is graded against the full window, and its leading
  or trailing empty hours are never filled.
- `diurnal_profile` does not remove a trend before taking hour-of-day medians.
  On a series with a steady trend the profile fill is less accurate than the
  linear fill; the synthetic conductance ramp in `examples/quickstart.py` shows
  this. Hours of day with fewer than 2 observed values get no profile, so short
  records give a partial profile.
- The backtest scores both methods for every parameter, whether or not the
  pipeline would use the profile method for it. Sampled windows can overlap.
- A station dropped from `silver.stations` for missing coordinates does not
  appear in `gold.station_health` or the GeoJSON built from it.
- A water system serving several counties adds its full population to each.
