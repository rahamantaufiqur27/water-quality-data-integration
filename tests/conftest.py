"""Offline fixtures: a small synthetic payload shaped like the USGS IV response."""

from __future__ import annotations

import datetime as dt
import math

import pytest

START = dt.datetime(2026, 3, 1, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
HOURS = 96  # four days of 15-minute readings


def _series(site_no, name, county, lat, lon, code, unit, values, site_type="ST"):
    points = [
        {"value": str(v), "qualifiers": ["P"],
         "dateTime": (START + dt.timedelta(minutes=15 * i)).isoformat(timespec="milliseconds")}
        for i, v in enumerate(values) if v is not None
    ]
    return {
        "sourceInfo": {
            "siteName": name,
            "siteCode": [{"value": site_no, "network": "NWIS", "agencyCode": "USGS"}],
            "geoLocation": {"geogLocation": {"srs": "EPSG:4326", "latitude": lat, "longitude": lon}},
            "siteProperty": [
                {"value": site_type, "name": "siteTypeCd"}, {"value": "12030203", "name": "hucCd"},
                {"value": "48", "name": "stateCd"}, {"value": county, "name": "countyCd"},
            ],
        },
        "variable": {
            "variableCode": [{"value": code}], "unit": {"unitCode": unit},
            "noDataValue": -999999.0,
        },
        "values": [{"value": points}],
    }


def temperature(n):
    """Smooth daily cycle around 18 degC."""
    return [round(18 + 3 * math.sin(2 * math.pi * (i / 96.0)), 2) for i in range(n)]


@pytest.fixture
def payloads():
    n = HOURS * 4
    good = temperature(n)

    spiky = temperature(n)
    spiky[100] = 39.0                      # isolated spike
    spiky[200] = 80.0                      # outside plausible range
    spiky[250] = -999999.0                 # agency no-data sentinel

    gappy = temperature(n)
    for i in range(120, 132):              # 3-hour gap
        gappy[i] = None
    for i in range(200, 280):              # 20-hour gap
        gappy[i] = None

    dead = temperature(n)
    for i in range(96, n):                 # stops reporting after day one
        dead[i] = None

    stuck_ph = [7.8] * n                   # flatlined pH sensor
    well = [21.4] * n                      # aquifer temperature: constant by nature

    series = [
        _series("01000001", "Clean Creek", "48001", 30.10, -94.10, "00010", "deg C", good),
        _series("01000002", "Spiky River", "48001", 30.20, -94.20, "00010", "deg C", spiky),
        _series("01000003", "Gappy Bayou", "48003", 30.30, -94.30, "00010", "deg C", gappy),
        _series("01000004", "Dead Station", "48003", 30.40, -94.40, "00010", "deg C", dead),
        _series("01000001", "Clean Creek", "48001", 30.10, -94.10, "00400", "std units", stuck_ph),
        _series("01000005", "Aquifer Well", "48001", 30.50, -94.50, "00010", "deg C", well, "GW"),
        _series("01000006", "Silent Gauge", "48005", 30.60, -94.60, "00010", "deg C", []),
    ]
    return [{"value": {"timeSeries": series}}]


ECHO_CSV = '''"PWSName","PWSId","StateCode","CountiesServed","PWSTypeCode","PrimarySourceCode","PopulationServedCount","PWSActivityCode","OwnerTypeCode","QtrsWithVio","SeriousViolator","HealthFlag","FIPSCodes","CurrVioFlag","ViolationCategories"
"CITY OF ALPHA","TX0000001","TX","Anderson","CWS","SW","50000","A","L","2","No","Yes","48001","1","Health-based"
"ALPHA RURAL WSC","TX0000002","TX","Anderson","CWS","GW","1200","A","P","0","No","No","48001","0",
"BETA REGIONAL","TX0000003","TX","Andrews, Anderson","CWS","SWP","30000","A","L","0","No","No","48003, 48001","0",
"CLOSED PARK","TX0000004","TX","Andrews","TNCWS","GW","25","I","P","0","No","No","48003","0",
"GAMMA CITY","TX0000005","TX","Angelina","CWS","SW","9000","A","L","1","Yes","No","48005","0","Monitoring and Reporting"
'''


@pytest.fixture
def echo_csv():
    return ECHO_CSV
