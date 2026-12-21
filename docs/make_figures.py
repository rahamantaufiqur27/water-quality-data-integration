"""Regenerate the README figures from a built warehouse.

    python docs/make_figures.py warehouse.duckdb
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from wqdi import impute
from wqdi.config import PARAMETERS
from wqdi.export import STATUS_COLORS
from wqdi.warehouse import Warehouse

OUT = Path(__file__).parent / "figures"


def station_map(wh: Warehouse) -> None:
    stations = wh.table("gold.station_health")
    fig, ax = plt.subplots(figsize=(7, 6))
    for status, color in STATUS_COLORS.items():
        part = stations[stations["status"] == status]
        ax.scatter(part["longitude"], part["latitude"], s=38, c=color, edgecolor="#222",
                   linewidth=0.5, label=f"{status.replace('_', ' ')} ({len(part)})")
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    ax.set_title("USGS continuous water-quality stations by sensor health")
    ax.set_aspect(1.15)
    ax.grid(alpha=0.25)
    ax.legend(frameon=False, loc="lower left")
    fig.tight_layout()
    fig.savefig(OUT / "station_health.png", dpi=150)
    plt.close(fig)


def backtest_chart(wh: Warehouse) -> None:
    result = impute.backtest(wh.table("silver.readings_hourly"), trials=5, seed=0)
    codes = [c for c in PARAMETERS if c in set(result["parameter_cd"])]
    fig, axes = plt.subplots(1, len(codes), figsize=(3.1 * len(codes), 3.2))
    for ax, code in zip(axes, codes):
        part = result[result["parameter_cd"] == code]
        for method, color in (("linear", "#1565c0"), ("profile", "#ef6c00")):
            line = part[part["method"] == method]
            ax.plot(line["gap_hours"], line["mae"], marker="o", color=color, label=method)
        ax.set_title(PARAMETERS[code].name.replace("_", " "), fontsize=10)
        ax.set_xlabel("gap length (h)")
        ax.set_ylabel(f"mean abs. error ({PARAMETERS[code].unit})")
        ax.set_xticks(sorted(part["gap_hours"].unique()))
        ax.set_ylim(bottom=0)
        ax.grid(alpha=0.25)
    axes[0].legend(frameon=False)
    fig.tight_layout()
    fig.savefig(OUT / "gap_fill_backtest.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    warehouse = Warehouse(sys.argv[1] if len(sys.argv) > 1 else "warehouse.duckdb")
    try:
        station_map(warehouse)
        backtest_chart(warehouse)
    finally:
        warehouse.close()
