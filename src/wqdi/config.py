"""Monitored parameters and the quality-control thresholds applied to them.

The limits are gross plausibility bounds for in-situ sondes, not regulatory
criteria. A reading outside them is treated as an instrument problem. They are
deliberately wide (estuarine stations on the Texas coast legitimately report
specific conductance above 50,000 uS/cm) and should be tightened per station
when local climatology is available.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Parameter:
    code: str            # USGS parameter code
    name: str            # harmonized column-safe name
    unit: str
    valid_min: float
    valid_max: float
    spike_floor: float   # smallest deviation ever treated as a spike
    flatline_hours: int  # identical readings for this long are suspect
    diurnal: bool        # follows a daily cycle (decides the gap-fill method)


PARAMETERS: dict[str, Parameter] = {
    p.code: p
    for p in (
        Parameter("00010", "water_temperature", "degC", -1.0, 45.0, 1.0, 48, True),
        Parameter("00095", "specific_conductance", "uS/cm", 0.0, 100_000.0, 25.0, 24, False),
        Parameter("00300", "dissolved_oxygen", "mg/L", 0.0, 25.0, 1.0, 24, True),
        Parameter("00400", "ph", "std units", 2.0, 12.0, 0.5, 72, True),
        Parameter("63680", "turbidity", "FNU", 0.0, 4000.0, 10.0, 24, False),
    )
}

# A reading is a spike when it departs from the local rolling median by more
# than SPIKE_K robust standard deviations (and by more than the spike floor).
SPIKE_K = 8.0
SPIKE_WINDOW = 9  # readings, centered

# Imputation limits, in hours. Gaps up to MAX_LINEAR_GAP_HOURS are filled by a
# straight line. Longer gaps, up to MAX_PROFILE_GAP_HOURS, use the daily-profile
# method for diurnal parameters and a straight line for the rest; the backtest
# on live data showed the profile method only helps where a daily cycle exists.
MAX_LINEAR_GAP_HOURS = 6
MAX_PROFILE_GAP_HOURS = 48

# Sensor health thresholds used by gold.sensor_health.
HEALTH = {
    "faulty_completeness": 0.50,
    "degraded_completeness": 0.90,
    "faulty_out_of_range_rate": 0.05,
    "degraded_spike_rate": 0.01,
    "degraded_flatline_rate": 0.20,
    "stale_hours": 24,
}
