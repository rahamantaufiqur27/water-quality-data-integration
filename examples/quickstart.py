"""Quickstart: run the wqdi layers on a small synthetic dataset, offline."""

import datetime as dt
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from wqdi import export, impute, pipeline  # noqa: E402
from wqdi.config import PARAMETERS  # noqa: E402
from wqdi.extract import echo, usgs  # noqa: E402
from wqdi.warehouse import Warehouse  # noqa: E402

# All inputs below are synthetic. Nothing is downloaded and no agency data is read.
START = dt.datetime(2026, 3, 1, tzinfo=dt.timezone.utc)
N = 6 * 96  # six days of 15-minute readings
NO_DATA = -999999.0
ECHO_CSV = '''"PWSName","PWSId","StateCode","CountiesServed","PWSTypeCode","PrimarySourceCode","PopulationServedCount","PWSActivityCode","OwnerTypeCode","QtrsWithVio","SeriousViolator","HealthFlag","FIPSCodes","CurrVioFlag","ViolationCategories"
"SYNTHETIC CITY","TX9000001","TX","Anderson","CWS","SW","40000","A","L","0","No","No","48001","0",
"SYNTHETIC TOWN","TX9000002","TX","Andrews","CWS","SW","8000","A","L","1","No","Yes","48003","1","Health-based"
'''


def cycle(mean, amplitude):
    """A smooth daily cycle sampled every 15 minutes."""
    return [round(mean + amplitude * math.sin(2 * math.pi * i / 96), 2) for i in range(N)]


def series(site_no, name, county, lat, code, values):
    """One time series shaped like the USGS instantaneous-values JSON response."""
    points = [{"value": str(v), "qualifiers": ["P"],
               "dateTime": (START + dt.timedelta(minutes=15 * i)).isoformat()}
              for i, v in enumerate(values) if v is not None]
    props = {"siteTypeCd": "ST", "hucCd": "12030203", "stateCd": "48", "countyCd": county}
    return {
        "sourceInfo": {
            "siteName": name, "siteCode": [{"value": site_no, "agencyCode": "USGS"}],
            "geoLocation": {"geogLocation": {"latitude": lat, "longitude": -94.0}},
            "siteProperty": [{"name": k, "value": v} for k, v in props.items()]},
        "variable": {"variableCode": [{"value": code}], "noDataValue": NO_DATA},
        "values": [{"value": points}],
    }


def synthetic_payloads():
    oxygen = cycle(8.0, 1.5)
    oxygen[100], oxygen[200], oxygen[300] = 14.0, 30.0, NO_DATA  # spike, out of range, no data
    gappy = cycle(18.0, 3.0)
    gappy[80:96] = [None] * 16      # 4-hour gap
    gappy[240:320] = [None] * 80    # 20-hour gap
    conductance = [round(500 + 0.1 * i, 1) for i in range(N)]
    conductance[200:248] = [None] * 48  # 12-hour gap
    stopped = cycle(18.0, 3.0)[:192] + [None] * (N - 192)  # reports for two days only
    return [{"value": {"timeSeries": [
        series("09000001", "Synthetic Creek", "48001", 30.1, "00010", cycle(18.0, 3.0)),
        series("09000001", "Synthetic Creek", "48001", 30.1, "00300", oxygen),
        series("09000002", "Synthetic River", "48001", 30.2, "00010", gappy),
        series("09000002", "Synthetic River", "48001", 30.2, "00095", conductance),
        series("09000003", "Synthetic Outfall", "48003", 30.3, "00010", stopped),
    ]}}]


def main():
    wh = Warehouse(":memory:")
    stations, readings = usgs.parse_iv(synthetic_payloads())
    wh.load_bronze("usgs_stations", stations, "synthetic")
    wh.load_bronze("usgs_readings", readings, "synthetic")
    wh.load_bronze("echo_water_systems", echo.parse_systems(ECHO_CSV), "synthetic")
    summary = pipeline.transform(wh, with_systems=True)
    names = {code: p.name for code, p in PARAMETERS.items()}
    fmt = "{:.3f}".format

    print(f"Stations: {summary['stations']}, readings: {summary['readings']}")
    print("Quality flags:", dict(sorted(summary["qc_flags"].items())))
    print("Hourly fill methods:", dict(sorted(summary["fill_methods"].items())))
    print("\nSensor health:")
    health = wh.table("gold.sensor_health").sort_values(["site_no", "parameter_cd"])
    health.insert(1, "parameter", health["parameter_cd"].map(names))
    print(health[["site_no", "parameter", "completeness", "status", "reasons"]]
          .to_string(index=False, float_format=fmt))
    print("\nCounty summary:")
    county = wh.table("gold.county_summary").sort_values("county_fips")
    print(county[["county_fips", "surface_water_systems", "stations",
                  "stations_healthy", "monitoring_gap"]].to_string(index=False))
    print("\nGap-fill backtest, mean absolute error in the parameter's units:")
    result = impute.backtest(wh.table("silver.readings_hourly"), gap_hours=(6, 24))
    result.insert(0, "parameter", result.pop("parameter_cd").map(names))
    print(result.to_string(index=False, float_format=fmt))
    print(f"\nGeoJSON features: {len(export.stations_geojson(wh)['features'])}")
    wh.close()


if __name__ == "__main__":
    main()
