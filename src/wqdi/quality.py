"""Quality-control flags for continuous sensor readings.

Every reading gets exactly one flag, in this order of precedence:

missing        the agency reported no value
out_of_range   outside the gross plausibility bounds for the parameter
spike          isolated departure from the local rolling median
flatline       the same value repeated for an implausibly long time
ok             none of the above

``flatline`` is advisory. The value is kept, because a stable river in winter
or a sensor reporting to one decimal place can repeat a value for days without
anything being wrong; the flag only feeds the sensor diagnostics. Wells and
springs are exempt from the test altogether, since aquifer water is expected to
hold a constant temperature and chemistry.

The spike test compares each reading with a centered rolling median, so a
sustained step change (a storm raising turbidity, a tide raising conductance)
moves the median with it and is not flagged. Only isolated excursions are.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .config import PARAMETERS, SPIKE_K, SPIKE_WINDOW, Parameter

KEYS = ["site_no", "parameter_cd"]

# Readings carrying these flags are used downstream; the rest are discarded.
USABLE_FLAGS = ("ok", "flatline")


def flag_readings(readings: pd.DataFrame,
                  parameters: dict[str, Parameter] = PARAMETERS,
                  flatline_exempt_sites: frozenset[str] | set[str] = frozenset()) -> pd.DataFrame:
    """Return readings sorted by sensor and time with a ``qc_flag`` column.

    ``flatline_exempt_sites`` lists site numbers (wells, springs) where a
    constant value is the expected behaviour.
    """
    df = readings.sort_values(KEYS + ["observed_at"]).reset_index(drop=True)
    if df.empty:
        return df.assign(qc_flag=pd.Series(dtype="object"))
    value = df["value"].astype(float)

    lo = df["parameter_cd"].map(lambda c: parameters[c].valid_min if c in parameters else -np.inf)
    hi = df["parameter_cd"].map(lambda c: parameters[c].valid_max if c in parameters else np.inf)
    floor = df["parameter_cd"].map(lambda c: parameters[c].spike_floor if c in parameters else 0.0)
    flat_hours = df["parameter_cd"].map(
        lambda c: parameters[c].flatline_hours if c in parameters else 24)

    missing = value.isna()
    out_of_range = (value < lo) | (value > hi)

    # Spike: deviation from the rolling median, scaled by a rolling MAD.
    plausible = value.where(~out_of_range)
    by_sensor = plausible.groupby([df[k] for k in KEYS], sort=False)
    median = by_sensor.transform(
        lambda s: s.rolling(SPIKE_WINDOW, center=True, min_periods=3).median())
    deviation = (plausible - median).abs()
    mad = deviation.groupby([df[k] for k in KEYS], sort=False).transform(
        lambda s: s.rolling(4 * SPIKE_WINDOW + 1, center=True, min_periods=5).median())
    spike = deviation > np.maximum(SPIKE_K * 1.4826 * mad.fillna(0.0), floor)

    # Flatline: duration of each run of identical consecutive values.
    sensor_change = (df[KEYS] != df[KEYS].shift()).any(axis=1)
    run_start = sensor_change | (value != value.shift()) | missing
    run_id = run_start.cumsum()
    times = df["observed_at"]
    duration = times.groupby(run_id).transform("max") - times.groupby(run_id).transform("min")
    flatline = ((~missing) & (duration >= pd.to_timedelta(flat_hours, unit="h"))
                & ~df["site_no"].isin(flatline_exempt_sites))

    flag = np.select(
        [missing, out_of_range, spike, flatline],
        ["missing", "out_of_range", "spike", "flatline"],
        default="ok",
    )
    return df.assign(qc_flag=flag)
