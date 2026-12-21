"""USGS National Water Information System: continuous (instantaneous) sensor values.

Service documentation: https://waterservices.usgs.gov/docs/instantaneous-values/
"""

from __future__ import annotations

from typing import Iterable

import pandas as pd

from . import http

IV_URL = "https://waterservices.usgs.gov/nwis/iv/"
SITE_URL = "https://waterservices.usgs.gov/nwis/site/"

STATION_COLUMNS = [
    "site_no", "agency_cd", "station_name", "site_type", "latitude",
    "longitude", "huc_cd", "state_fips", "county_fips",
]
READING_COLUMNS = [
    "site_no", "parameter_cd", "observed_at", "value_raw", "qualifiers",
    "unit", "no_data_value",
]


def list_sites(state: str, parameter_codes: Iterable[str], *, session=None) -> list[str]:
    """Active sites in a state that report any of the parameters continuously."""
    params = {"format": "rdb", "stateCd": state.lower(), "siteStatus": "active",
              "hasDataTypeCd": "iv", "parameterCd": ",".join(parameter_codes)}
    text = http.get(SITE_URL, params, session=session).text
    rows = [line.split("\t") for line in text.splitlines()
            if line and not line.startswith("#")]
    if len(rows) < 3:
        return []
    column = rows[0].index("site_no")
    return sorted({row[column] for row in rows[2:]})  # rows[1] is the RDB format line


def fetch_iv(parameter_codes: Iterable[str], days: int, *, state: str | None = None,
             sites: Iterable[str] | None = None, batch_size: int = 20,
             session=None) -> list[dict]:
    """Download instantaneous values in batches of sites.

    Exactly one of ``state`` (two-letter postal code) or ``sites`` is required.
    A statewide request is resolved to its site list first, because a single
    statewide response is large enough to be cut off in transit.
    Returns the raw JSON payloads so they can be archived before parsing.
    """
    if bool(state) == bool(sites):
        raise ValueError("give exactly one of state or sites")
    codes = list(parameter_codes)
    site_list = list(sites) if sites else list_sites(state, codes, session=session)
    payloads = []
    for start in range(0, len(site_list), batch_size):
        params = {"format": "json", "parameterCd": ",".join(codes),
                  "period": f"P{int(days)}D", "siteStatus": "active",
                  "sites": ",".join(site_list[start:start + batch_size])}
        payloads.append(http.get(IV_URL, params, session=session).json())
    return payloads


def parse_iv(payloads: Iterable[dict]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Flatten WaterML-JSON payloads into station and reading tables."""
    stations: dict[str, dict] = {}
    readings: list[tuple] = []
    for payload in payloads:
        for series in payload.get("value", {}).get("timeSeries", []):
            info = series["sourceInfo"]
            code = info["siteCode"][0]
            site_no = code["value"]
            props = {p["name"]: p["value"] for p in info.get("siteProperty", [])}
            geo = info.get("geoLocation", {}).get("geogLocation", {})
            stations.setdefault(site_no, {
                "site_no": site_no,
                "agency_cd": code.get("agencyCode"),
                "station_name": info.get("siteName"),
                "site_type": props.get("siteTypeCd"),
                "latitude": geo.get("latitude"),
                "longitude": geo.get("longitude"),
                "huc_cd": props.get("hucCd"),
                "state_fips": props.get("stateCd"),
                "county_fips": props.get("countyCd"),
            })
            variable = series["variable"]
            parameter_cd = variable["variableCode"][0]["value"]
            unit = variable.get("unit", {}).get("unitCode")
            no_data = variable.get("noDataValue")
            # A site can report the same parameter from several sensors
            # (e.g. top and bottom of the water column); each arrives as its
            # own block and is kept, to be reconciled in the silver layer.
            for block in series.get("values", []):
                for point in block.get("value", []):
                    readings.append((
                        site_no, parameter_cd, point["dateTime"], point["value"],
                        ",".join(point.get("qualifiers", [])), unit, no_data,
                    ))
    stations_df = pd.DataFrame(list(stations.values()), columns=STATION_COLUMNS)
    readings_df = pd.DataFrame(readings, columns=READING_COLUMNS)
    return stations_df, readings_df
