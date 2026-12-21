"""End-to-end tests on the offline fixture: no network access needed."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from wqdi import export, impute, pipeline, quality
from wqdi.extract import echo, usgs
from wqdi.warehouse import Warehouse


@pytest.fixture
def warehouse(payloads, echo_csv):
    wh = Warehouse(":memory:")
    stations, readings = usgs.parse_iv(payloads)
    wh.load_bronze("usgs_stations", stations, "fixture")
    wh.load_bronze("usgs_readings", readings, "fixture")
    wh.load_bronze("echo_water_systems", echo.parse_systems(echo_csv), "fixture")
    summary = pipeline.transform(wh, with_systems=True)
    yield wh, summary
    wh.close()


def test_parse_iv_shapes(payloads):
    stations, readings = usgs.parse_iv(payloads)
    assert len(stations) == 6
    assert set(readings["parameter_cd"]) == {"00010", "00400"}
    assert stations.set_index("site_no").loc["01000001", "county_fips"] == "48001"


def test_silver_readings_are_utc_and_typed(warehouse):
    wh, _ = warehouse
    first = wh.con.execute(
        "SELECT min(observed_at) FROM silver.readings WHERE site_no = '01000001'").fetchone()[0]
    assert str(first) == "2026-03-01 06:00:00"   # midnight CST
    sentinel = wh.con.execute(
        "SELECT count(*) FROM silver.readings WHERE value = -999999").fetchone()[0]
    assert sentinel == 0


def test_reingesting_a_batch_does_not_duplicate(payloads):
    wh = Warehouse(":memory:")
    stations, readings = usgs.parse_iv(payloads)
    for _ in range(2):
        wh.load_bronze("usgs_stations", stations, "fixture")
        wh.load_bronze("usgs_readings", readings, "fixture")
    wh.run_models("silver", only="stations")
    wh.run_models("silver", only="readings")
    assert wh.con.execute("SELECT count(*) FROM bronze.usgs_readings").fetchone()[0] == 2 * len(readings)
    assert wh.con.execute("SELECT count(*) FROM silver.readings").fetchone()[0] == len(readings)
    assert wh.con.execute("SELECT count(*) FROM silver.stations").fetchone()[0] == 6
    wh.close()


def test_qc_flags(warehouse):
    wh, _ = warehouse
    qc = wh.table("silver.readings_qc")
    spiky = qc[(qc.site_no == "01000002")].reset_index(drop=True)
    assert spiky.loc[100, "qc_flag"] == "spike"
    assert spiky.loc[200, "qc_flag"] == "out_of_range"
    assert spiky.loc[250, "qc_flag"] == "missing"
    assert (spiky["qc_flag"] == "ok").sum() == len(spiky) - 3
    clean = qc[(qc.site_no == "01000001") & (qc.parameter_cd == "00010")]
    assert (clean["qc_flag"] == "ok").all()
    stuck = qc[(qc.site_no == "01000001") & (qc.parameter_cd == "00400")]
    assert (stuck["qc_flag"] == "flatline").all()
    well = qc[qc.site_no == "01000005"]                 # groundwater: constant is normal
    assert (well["qc_flag"] == "ok").all()


def test_step_change_is_not_a_spike():
    times = pd.date_range("2026-01-01", periods=200, freq="15min")
    values = np.r_[np.full(100, 20.0), np.full(100, 400.0)] + np.tile([0.0, 1.0], 100)
    frame = pd.DataFrame({"site_no": "x", "parameter_cd": "63680",
                          "observed_at": times, "value": values})
    assert (quality.flag_readings(frame)["qc_flag"] == "ok").all()


def test_imputation_labels_and_limits(warehouse):
    wh, _ = warehouse
    hourly = wh.table("silver.readings_hourly")
    gappy = hourly[hourly.site_no == "01000003"]
    counts = gappy["fill_method"].value_counts().to_dict()
    assert counts["linear"] == 3          # the 3-hour gap
    assert counts["profile"] == 20        # the 20-hour gap
    assert gappy["value_filled"].notna().all()
    dead = hourly[hourly.site_no == "01000004"]
    assert (dead["fill_method"] == "none").sum() == 72   # trailing gap is never filled
    observed = hourly[hourly.fill_method == "observed"]
    assert (observed["value_observed"] == observed["value_filled"]).all()


def test_profile_fill_beats_linear_on_a_daily_cycle():
    hours = pd.date_range("2026-01-01", periods=24 * 10, freq="h")
    truth = 18 + 3 * np.sin(2 * np.pi * hours.hour.to_numpy() / 24)
    masked = truth.copy()
    masked[100:120] = np.nan
    hod = hours.hour.to_numpy()
    linear, _ = impute.fill_series(masked, hod, method="linear")
    profile, _ = impute.fill_series(masked, hod, method="profile")
    err_linear = np.abs(linear[100:120] - truth[100:120]).mean()
    err_profile = np.abs(profile[100:120] - truth[100:120]).mean()
    assert err_profile < 0.05 < err_linear


def test_backtest_reports_both_methods(warehouse):
    wh, _ = warehouse
    result = impute.backtest(wh.table("silver.readings_hourly"), gap_hours=(3, 12), trials=2)
    assert set(result["method"]) == {"linear", "profile"}
    assert (result["mae"] >= 0).all()


def test_sensor_health_grades(warehouse):
    wh, summary = warehouse
    health = wh.table("gold.sensor_health").set_index(["site_no", "parameter_cd"])
    assert health.loc[("01000001", "00010"), "status"] == "healthy"
    assert health.loc[("01000001", "00400"), "status"] == "degraded"    # flatlined, value kept
    assert health.loc[("01000001", "00400"), "reasons"] == "flatlined"
    assert health.loc[("01000005", "00010"), "status"] == "healthy"
    assert health.loc[("01000003", "00010"), "status"] == "degraded"    # incomplete record
    assert health.loc[("01000004", "00010"), "status"] == "faulty"      # stopped reporting
    assert "stopped reporting" in health.loc[("01000004", "00010"), "reasons"]
    assert sum(summary["sensor_status"].values()) == 6
    stations = wh.table("gold.station_health").set_index("site_no")
    assert stations.loc["01000006", "status"] == "no_data"   # listed, returned nothing
    assert stations.loc["01000006", "sensors"] == 0
    assert stations.loc["01000001", "status"] == "degraded"  # worst sensor wins
    assert summary["station_status"]["no_data"] == 1


def test_county_summary_joins_both_agencies(warehouse):
    wh, _ = warehouse
    county = wh.table("gold.county_summary").set_index("county_fips")
    # 48001: Alpha (50,000) + Alpha Rural (1,200) + Beta Regional (30,000, multi-county)
    assert county.loc["48001", "population_served"] == 81200
    assert county.loc["48001", "systems_health_violation"] == 1
    assert county.loc["48001", "stations"] == 3
    # 48003: the inactive system is excluded; both of its stations have problems
    assert county.loc["48003", "active_systems"] == 1
    assert bool(county.loc["48003", "monitoring_gap"])
    # 48005 has a surface-water system and only a station that returned nothing
    assert county.loc["48005", "stations"] == 0
    assert bool(county.loc["48005", "monitoring_gap"])


def test_exports(warehouse, tmp_path):
    wh, _ = warehouse
    paths = export.write_outputs(wh, tmp_path)
    geojson = json.loads(paths["stations_geojson"].read_text(encoding="utf-8"))
    assert geojson["type"] == "FeatureCollection"
    assert len(geojson["features"]) == 6
    feature = next(f for f in geojson["features"] if f["properties"]["site_no"] == "01000001")
    assert feature["geometry"]["coordinates"] == [-94.1, 30.1]
    assert "water_temperature" in feature["properties"]
    assert "NaN" not in paths["stations_geojson"].read_text(encoding="utf-8")
    assert paths["map_html"].read_text(encoding="utf-8").count("__GEOJSON__") == 0
    assert paths["county_summary_csv"].exists()


def test_rebuild_replays_bronze(payloads, echo_csv, tmp_path):
    db = tmp_path / "wh.duckdb"
    wh = Warehouse(db)
    stations, readings = usgs.parse_iv(payloads)
    wh.load_bronze("usgs_stations", stations, "fixture")
    wh.load_bronze("usgs_readings", readings, "fixture")
    wh.close()
    summary = pipeline.rebuild(db, tmp_path / "out")
    assert summary["stations"] == 6
    assert "county_summary_csv" not in summary["outputs"]   # no EPA data was loaded
    assert (tmp_path / "out" / "map.html").exists()


def test_non_diurnal_parameters_are_filled_linearly():
    hours = pd.date_range("2026-01-01", periods=24 * 6, freq="h")
    values = np.linspace(400.0, 500.0, len(hours))
    values[50:62] = np.nan                                   # 12-hour gap
    frame = pd.DataFrame({"site_no": "x", "hour": hours, "value_observed": values, "n_obs": 4})
    conductance = impute.impute(frame.assign(parameter_cd="00095"))
    oxygen = impute.impute(frame.assign(parameter_cd="00300"))
    assert set(conductance["fill_method"]) == {"observed", "linear"}
    assert set(oxygen["fill_method"]) == {"observed", "profile"}
