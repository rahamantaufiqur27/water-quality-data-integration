# Water quality data integration

[![tests](../../actions/workflows/tests.yml/badge.svg)](../../actions/workflows/tests.yml)

A Python pipeline that pulls continuous water-quality sensor data from the U.S.
Geological Survey and drinking-water system records from the U.S. Environmental
Protection Agency into one layered warehouse, grades the health of every
sensor, fills short gaps with labelled estimates, and writes GIS-ready layers.

The two agencies describe the same water from opposite ends. USGS measures
rivers, lakes and aquifers by station number. EPA regulates the utilities that
treat that water, by system ID. Neither dataset references the other. This
project puts them on one clock and one geography so that a question such as
*which counties drink surface water that nobody is currently measuring?* can be
answered with a query instead of a records request.

## What it does

| Stage | Result |
|---|---|
| Extract | USGS NWIS instantaneous values (temperature, specific conductance, dissolved oxygen, pH, turbidity) and EPA ECHO Safe Drinking Water Act system records, with retry and throttling handled |
| Bronze | Raw records as served, append-only, stamped with source and load time; the raw USGS response is also archived to disk |
| Silver | Typed readings on a UTC clock, de-duplicated, no-data sentinels removed; one quality flag per reading; a gap-free hourly series with every filled hour labelled |
| Gold | Daily statistics, per-sensor diagnostics with plain-language reasons, station roll-up, county summary joining both agencies |
| Export | `stations.geojson`, `sensor_health.csv`, `county_summary.csv`, and a standalone `map.html` |

Design notes are in [docs/architecture.md](docs/architecture.md).

## Quick start

```bash
pip install -e ".[dev]"
pytest                                   # 14 offline tests, no network needed

wqdi run --state TX --days 10            # live pull, builds warehouse.duckdb and output/
wqdi rebuild                             # recompute everything from stored raw data
wqdi backtest --trials 5                 # measure gap-filling error on real readings
```

A smaller pull for a first try:

```bash
wqdi run --sites 08067000 08068500 08057000 --days 3
```

The outputs open directly in ArcGIS Pro, ArcGIS Online or QGIS as point
layers; `map.html` opens in a browser.

## Results from a live run

Texas, 10–20 December 2026. USGS data in this window are provisional.

**Sensor network**

| | |
|---|---|
| Stations listed by USGS for these parameters | 106 |
| Stations that returned at least one reading | 77 |
| Stations that returned nothing in ten days | 29 |
| Sensors (one parameter at one station) | 260 |
| Readings after de-duplication | 234,511 |
| Readings flagged `missing` (agency no-data value) | 10,856 |
| Readings flagged `spike` | 1,140 |
| Readings flagged `flatline` (advisory) | 3,726 |
| Sensors graded healthy / degraded / faulty | 220 / 25 / 15 |

![Station health](docs/figures/station_health.png)

Fourteen of the fifteen faulty sensors were transmitting but sent only the
no-data value for the whole window. A dashboard that plots "stations online"
would count every one of them as working.

**Drinking-water systems**

| | |
|---|---|
| Texas system records in ECHO | 16,644 |
| Active systems | 7,430 |
| Active systems on surface water (own or purchased) | 1,573 |
| Active systems flagged for a health-based violation | 417 |
| Counties with at least one surface-water system | 170 |
| Of those, counties with no healthy USGS water-quality station | 148 |

**Gap filling**

Hours that were actually measured were hidden and re-estimated by both
methods (5 windows per sensor and gap length).

![Gap-filling backtest](docs/figures/gap_fill_backtest.png)

| Parameter | 24 h gap, linear | 24 h gap, daily profile |
|---|---|---|
| Water temperature (°C) | 0.63 | **0.35** |
| Dissolved oxygen (mg/L) | 0.58 | **0.24** |
| pH | 0.074 | **0.064** |
| Specific conductance (µS/cm) | **84** | 134 |
| Turbidity (FNU) | **4.0** | 4.1 |

The daily-profile method roughly halves the error for temperature and
dissolved oxygen on long gaps and makes it worse for specific conductance,
which has no daily cycle. The pipeline was changed in response: the profile
method is now used only for parameters marked `diurnal` in
[`config.py`](src/wqdi/config.py), and only for gaps longer than six hours.

## Limitations

- **County is a coarse join.** A utility's intake can be in a different county
  from its customers, and a station in a county may be on a water body no
  utility uses. The monitoring-gap column is a screening indicator. Joining on
  watershed (HUC) and intake location is the next step.
- **Population is counted once per county served**, so a system serving three
  counties contributes its full population to each. County figures should not
  be summed to a state total.
- **Quality-control thresholds are general-purpose.** They are gross
  plausibility limits, not station climatology, and they have not been
  compared against the agency's own approved records.
- **Flatline is advisory.** A river in stable winter conditions can hold a
  value for days. Flagged values are kept; wells and springs are exempt.
- **Station count is not sensor coverage.** USGS is one of several agencies
  that monitor water quality. State and local networks are not yet included.
- **Ten days is a short window** for the diurnal profile. Longer pulls give the
  profile more days to learn from.

## Roadmap

- Water Quality Portal connector for state, tribal and local sampling results
- EPA Air Quality System connector, so air and water share one warehouse
- Watershed-based join between intakes and upstream stations
- Publishing the gold tables as hosted feature layers for ArcGIS dashboards
- Scheduled incremental loads

## Data sources

- U.S. Geological Survey, National Water Information System, Instantaneous
  Values Service. <https://waterservices.usgs.gov/>
- U.S. Environmental Protection Agency, Enforcement and Compliance History
  Online, SDWA web services. <https://echo.epa.gov/tools/web-services>

Both are public-domain U.S. Government data. This project is not affiliated
with or endorsed by either agency.

## Background

The pipeline implements the data acquisition and analysis layers of the
monitoring architecture described in:

> Rahaman, T. (2025). Smart Environmental Monitoring Systems for Air and Water
> Quality Management. *American Journal of Advanced Technology and Engineering
> Solutions*, 1(01), 1–19.

## More

- [Methods note](docs/METHODS.md)
- [Runnable example](examples/quickstart.py)
- [Changelog](CHANGELOG.md)

## License

MIT. See [LICENSE](LICENSE).
