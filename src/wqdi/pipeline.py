"""End-to-end run: extract -> bronze -> silver -> quality control -> gold -> export."""

from __future__ import annotations

import datetime as dt
import gzip
import json
from pathlib import Path

import pandas as pd

from . import export, impute, quality
from .config import PARAMETERS
from .extract import echo, usgs
from .warehouse import Warehouse


def _archive(payloads: list, raw_dir: Path, name: str) -> Path:
    """Keep the untouched agency response so any run can be replayed."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = raw_dir / f"{name}_{stamp}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump(payloads, handle)
    return path


def transform(wh: Warehouse, *, with_systems: bool) -> dict:
    """Build silver and gold from whatever is in bronze."""
    wh.run_models("silver", only="stations")
    wh.run_models("silver", only="readings")
    if with_systems:
        wh.run_models("silver", only="water_systems")

    readings = wh.table("silver.readings")
    stable_sites = wh.con.execute(
        "SELECT site_no FROM silver.stations "
        "WHERE site_type LIKE 'GW%' OR site_type LIKE 'SP%'").df()["site_no"]
    flagged = quality.flag_readings(readings, flatline_exempt_sites=set(stable_sites))
    wh.write("silver.readings_qc", flagged)
    hourly = impute.impute(impute.to_hourly(flagged))
    wh.write("silver.readings_hourly", hourly)

    wh.run_models("gold", only="station_parameter_daily")
    wh.run_models("gold", only="sensor_health")
    if with_systems:
        wh.run_models("gold", only="county_summary")

    return {
        "stations": int(wh.con.execute("SELECT count(*) FROM silver.stations").fetchone()[0]),
        "station_status": wh.table("gold.station_health")["status"].value_counts().to_dict(),
        "readings": len(flagged),
        "qc_flags": flagged["qc_flag"].value_counts().to_dict(),
        "hours": len(hourly),
        "fill_methods": hourly["fill_method"].value_counts().to_dict(),
        "sensor_status": wh.table("gold.sensor_health")["status"].value_counts().to_dict(),
    }


def run(*, state: str | None = None, sites: list[str] | None = None, days: int = 7,
        db_path: str | Path = "warehouse.duckdb", out_dir: str | Path = "output",
        raw_dir: str | Path | None = "data/raw", include_systems: bool = True) -> dict:
    """Pull live data and build every layer. Returns a run summary."""
    wh = Warehouse(db_path)
    try:
        payloads = usgs.fetch_iv(PARAMETERS, days, state=state, sites=sites)
        if raw_dir:
            _archive(payloads, Path(raw_dir), "usgs_iv")
        stations, readings = usgs.parse_iv(payloads)
        if readings.empty:
            raise RuntimeError("USGS returned no readings for this request")
        wh.load_bronze("usgs_stations", stations, usgs.IV_URL)
        wh.load_bronze("usgs_readings", readings, usgs.IV_URL)

        with_systems = bool(include_systems and state)
        if with_systems:
            systems = echo.fetch_systems(state)
            wh.load_bronze("echo_water_systems", systems, echo.BASE + "get_systems")

        summary = transform(wh, with_systems=with_systems)
        summary["outputs"] = {k: str(v) for k, v in export.write_outputs(wh, out_dir).items()}
        return summary
    finally:
        wh.close()


def rebuild(db_path: str | Path = "warehouse.duckdb", out_dir: str | Path = "output") -> dict:
    """Recompute silver, gold and the exports from bronze, without downloading.

    Use after changing a threshold or a cleaning rule: the raw records already
    in bronze are replayed through the current code.
    """
    wh = Warehouse(db_path)
    try:
        if not wh.has_table("bronze", "usgs_readings"):
            raise RuntimeError(f"{db_path} has no bronze data; run `wqdi run` first")
        summary = transform(wh, with_systems=wh.has_table("bronze", "echo_water_systems"))
        summary["outputs"] = {k: str(v) for k, v in export.write_outputs(wh, out_dir).items()}
        return summary
    finally:
        wh.close()


def run_backtest(db_path: str | Path, **kwargs) -> pd.DataFrame:
    """Imputation backtest on the hourly table of an existing warehouse."""
    wh = Warehouse(db_path)
    try:
        hourly = wh.table("silver.readings_hourly")
    finally:
        wh.close()
    result = impute.backtest(hourly, **kwargs)
    result.insert(1, "parameter", result["parameter_cd"].map(lambda c: PARAMETERS[c].name))
    result.insert(2, "unit", result["parameter_cd"].map(lambda c: PARAMETERS[c].unit))
    return result
