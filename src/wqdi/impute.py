"""Hourly regularization and gap-filling of sensor records.

Two fill methods are used, chosen by gap length:

linear    straight line between the readings on either side of the gap.
profile   the sensor's own hour-of-day pattern is removed, the remainder is
          interpolated linearly across the gap, and the pattern is added back.
          This keeps the daily cycle of temperature and dissolved oxygen that
          a straight line would cut through.

The profile method is applied only to parameters that have a daily cycle
(``Parameter.diurnal``). Specific conductance and turbidity are driven by
storms, releases and tides rather than the clock, and on live data a straight
line fills them more accurately at every gap length tested.

Gaps longer than the profile limit, and gaps at the start or end of a record,
are left empty. Every filled hour is labelled with the method that produced
it, so nothing downstream can mistake an estimate for a measurement.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .config import MAX_LINEAR_GAP_HOURS, MAX_PROFILE_GAP_HOURS, PARAMETERS
from .quality import USABLE_FLAGS

KEYS = ["site_no", "parameter_cd"]


def to_hourly(flagged: pd.DataFrame) -> pd.DataFrame:
    """Hourly median of usable readings, on a gap-free hourly grid."""
    cols = KEYS + ["hour", "value_observed", "n_obs"]
    if flagged.empty:
        return pd.DataFrame(columns=cols)
    good = flagged.loc[flagged["qc_flag"].isin(USABLE_FLAGS),
                       KEYS + ["observed_at", "value"]].copy()
    good["hour"] = good["observed_at"].dt.floor("h")
    hourly = (good.groupby(KEYS + ["hour"], sort=True)["value"]
              .agg(value_observed="median", n_obs="size").reset_index())
    all_hours = flagged["observed_at"].dt.floor("h")
    grid = pd.date_range(all_hours.min(), all_hours.max(), freq="h")
    sensors = flagged[KEYS].drop_duplicates()
    full = sensors.merge(pd.DataFrame({"hour": grid}), how="cross")
    out = full.merge(hourly, on=KEYS + ["hour"], how="left")
    out["n_obs"] = out["n_obs"].fillna(0).astype(int)
    return out[cols]


def _gap_runs(is_nan: np.ndarray) -> list[tuple[int, int]]:
    """(start, end_exclusive) of each interior run of NaN."""
    runs, n, i = [], len(is_nan), 0
    while i < n:
        if is_nan[i]:
            j = i
            while j < n and is_nan[j]:
                j += 1
            if i > 0 and j < n:
                runs.append((i, j))
            i = j
        else:
            i += 1
    return runs


def diurnal_profile(values: np.ndarray, hours_of_day: np.ndarray) -> np.ndarray:
    """Median departure from the series median, for each hour of the day."""
    profile = np.zeros(24)
    if np.isnan(values).all():
        return profile
    center = np.nanmedian(values)
    for h in range(24):
        sample = values[(hours_of_day == h) & ~np.isnan(values)]
        if len(sample) >= 2:
            profile[h] = np.median(sample) - center
    return profile


def fill_series(values: np.ndarray, hours_of_day: np.ndarray, *,
                max_linear: int = MAX_LINEAR_GAP_HOURS,
                max_profile: int = MAX_PROFILE_GAP_HOURS,
                method: str = "auto") -> tuple[np.ndarray, np.ndarray]:
    """Fill interior gaps of one hourly series.

    ``method`` is "auto" (choose by gap length), or "linear" / "profile" to
    force one method for every gap up to ``max_profile`` hours.
    Returns the filled values and a per-hour label.
    """
    values = np.asarray(values, dtype=float)
    filled = values.copy()
    labels = np.where(np.isnan(values), "none", "observed").astype(object)
    valid = ~np.isnan(values)
    if valid.sum() < 2:
        return filled, labels
    idx = np.arange(len(values))
    linear = np.interp(idx, idx[valid], values[valid])
    profile = diurnal_profile(values, hours_of_day)[hours_of_day]
    seasonal = np.interp(idx, idx[valid], (values - profile)[valid]) + profile
    for start, end in _gap_runs(~valid):
        length = end - start
        if length > max_profile:
            continue
        use = method
        if method == "auto":
            use = "linear" if length <= max_linear else "profile"
        filled[start:end] = (linear if use == "linear" else seasonal)[start:end]
        labels[start:end] = use
    return filled, labels


def impute(hourly: pd.DataFrame, **kwargs) -> pd.DataFrame:
    """Add ``value_filled`` and ``fill_method`` to an hourly table."""
    out = hourly.sort_values(KEYS + ["hour"]).reset_index(drop=True)
    filled = np.full(len(out), np.nan)
    labels = np.full(len(out), "none", dtype=object)
    hod = out["hour"].dt.hour.to_numpy() if len(out) else np.array([], dtype=int)
    values = out["value_observed"].to_numpy(dtype=float)
    for (_, parameter_cd), rows in out.groupby(KEYS, sort=False).indices.items():
        diurnal = PARAMETERS[parameter_cd].diurnal if parameter_cd in PARAMETERS else False
        options = {"method": "auto" if diurnal else "linear", **kwargs}
        filled[rows], labels[rows] = fill_series(values[rows], hod[rows], **options)
    return out.assign(value_filled=filled, fill_method=labels)


def backtest(hourly: pd.DataFrame, gap_hours=(3, 6, 12, 24), trials: int = 3,
             seed: int = 0) -> pd.DataFrame:
    """Hide measured hours, fill them back, and report the error.

    For each sensor and gap length, ``trials`` windows of fully measured hours
    are blanked and re-estimated with both methods. The result is the mean
    absolute error per parameter, gap length and method, in the parameter's
    own units.
    """
    rng = np.random.default_rng(seed)
    records = []
    hourly = hourly.sort_values(KEYS + ["hour"])
    for (_, parameter_cd), series in hourly.groupby(KEYS, sort=False):
        values = series["value_observed"].to_numpy(dtype=float)
        hod = series["hour"].dt.hour.to_numpy()
        observed = ~np.isnan(values)
        for gap in gap_hours:
            # windows that are fully observed with one observed hour each side
            span = gap + 2
            if len(values) < span + 48:
                continue
            ok = np.convolve(observed, np.ones(span, dtype=int), "valid") == span
            starts = np.flatnonzero(ok)
            if len(starts) == 0:
                continue
            for start in rng.choice(starts, size=min(trials, len(starts)), replace=False):
                masked = values.copy()
                lo, hi = start + 1, start + 1 + gap
                masked[lo:hi] = np.nan
                for method in ("linear", "profile"):
                    est, _ = fill_series(masked, hod, method=method,
                                         max_profile=max(gap_hours))
                    records.append((parameter_cd, gap, method,
                                    float(np.mean(np.abs(est[lo:hi] - values[lo:hi])))))
    frame = pd.DataFrame(records, columns=["parameter_cd", "gap_hours", "method", "abs_error"])
    if frame.empty:
        return frame.assign(n=pd.Series(dtype=int))
    return (frame.groupby(["parameter_cd", "gap_hours", "method"])["abs_error"]
            .agg(mae="mean", n="size").reset_index())
