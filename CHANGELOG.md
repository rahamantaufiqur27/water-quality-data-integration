# Changelog

All notable changes to this project are documented in this file. The format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- `docs/METHODS.md`: methods note covering the quality flags, gap filling,
  backtest and health grading, with formulas and threshold values.
- `examples/quickstart.py`: offline example that runs the pipeline layers on
  synthetic data.
- `tests/test_examples.py`: test that runs the example.
- `CHANGELOG.md`: this file.
- README: a "More" section linking to the files above.

## [0.1.0] - 2026-12-20

Initial release.

### Added

- Extractors for USGS NWIS instantaneous values and EPA ECHO Safe Drinking
  Water Act system records, with retry and backoff.
- DuckDB warehouse with bronze, silver and gold layers defined as SQL models.
- Quality flags for each reading (`missing`, `out_of_range`, `spike`,
  `flatline`, `ok`) and hourly gap filling by linear or daily-profile
  interpolation, with every filled hour labelled.
- Sensor and station health grading, daily statistics, and a county summary
  joining both agencies.
- Exports to GeoJSON, CSV and a standalone HTML map.
- `wqdi` command line interface (`run`, `rebuild`, `backtest`) and an offline
  test suite.
