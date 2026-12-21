"""EPA ECHO: public water systems and Safe Drinking Water Act compliance.

Service documentation: https://echo.epa.gov/tools/web-services
The service throttles anonymous clients and reports throttling as a JSON
``Error`` object with HTTP 200, so that case is retried here.
"""

from __future__ import annotations

import io
import time

import pandas as pd

from . import http

BASE = "https://echodata.epa.gov/echo/sdw_rest_services."

# Column IDs from the service's metadata endpoint.
COLUMNS = {
    1: "pws_name", 2: "pwsid", 4: "state_code", 6: "counties_served",
    10: "pws_type_code", 12: "primary_source_code", 14: "population_served",
    15: "activity_code", 17: "owner_type_code", 19: "quarters_with_violations",
    21: "serious_violator", 22: "health_based_violation", 48: "fips_codes",
    57: "current_violation_flag", 62: "violation_categories",
}


def _json(endpoint: str, params: dict, session=None, retries: int = 6) -> dict:
    for attempt in range(retries):
        results = http.get(BASE + endpoint, {"output": "JSON", **params},
                           session=session).json().get("Results", {})
        if "Error" not in results:
            return results
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"ECHO {endpoint} kept returning an error: {results['Error']}")


def fetch_systems(state: str, *, session=None) -> pd.DataFrame:
    """Return every public water system ECHO lists for a state, as strings."""
    query = _json("get_systems", {"p_st": state.upper()}, session)
    qid = query["QueryID"]
    qcolumns = ",".join(str(c) for c in COLUMNS)
    for attempt in range(6):
        resp = http.get(BASE + "get_download",
                        {"output": "CSV", "qid": qid, "qcolumns": qcolumns},
                        session=session)
        if not resp.text.lstrip().startswith("{"):  # throttle notice is JSON
            break
        time.sleep(5 * (attempt + 1))
    else:
        raise RuntimeError("ECHO get_download kept returning an error")
    return parse_systems(resp.text)


def parse_systems(csv_text: str) -> pd.DataFrame:
    frame = pd.read_csv(io.StringIO(csv_text), dtype=str)
    rename = {
        "PWSName": "pws_name", "PWSId": "pwsid", "StateCode": "state_code",
        "CountiesServed": "counties_served", "PWSTypeCode": "pws_type_code",
        "PrimarySourceCode": "primary_source_code",
        "PopulationServedCount": "population_served",
        "PWSActivityCode": "activity_code", "OwnerTypeCode": "owner_type_code",
        "QtrsWithVio": "quarters_with_violations",
        "SeriousViolator": "serious_violator", "HealthFlag": "health_based_violation",
        "FIPSCodes": "fips_codes", "CurrVioFlag": "current_violation_flag",
        "ViolationCategories": "violation_categories",
    }
    frame = frame.rename(columns=rename)
    return frame.reindex(columns=list(COLUMNS.values()))
