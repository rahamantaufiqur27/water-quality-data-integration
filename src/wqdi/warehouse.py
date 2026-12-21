"""DuckDB warehouse with bronze / silver / gold layers.

bronze  raw records exactly as each agency served them, append-only, all text
silver  typed, de-duplicated, harmonized and quality-flagged
gold    analysis-ready tables that dashboards and GIS layers read

DuckDB keeps the whole warehouse in one file, so the pipeline runs on a laptop.
The SQL is standard enough to move to a hosted warehouse without restructuring.
"""

from __future__ import annotations

import datetime as dt
from importlib import resources
from pathlib import Path

import duckdb
import pandas as pd

from .config import HEALTH

LAYERS = ("bronze", "silver", "gold", "meta")


class Warehouse:
    def __init__(self, path: str | Path = ":memory:"):
        self.con = duckdb.connect(str(path))
        for layer in LAYERS:
            self.con.execute(f"CREATE SCHEMA IF NOT EXISTS {layer}")
        self.con.execute("SET TimeZone = 'UTC'")
        self._write_thresholds()

    def _write_thresholds(self) -> None:
        frame = pd.DataFrame([HEALTH])  # noqa: F841 - read by DuckDB below
        self.con.execute("CREATE OR REPLACE TABLE meta.health_thresholds AS SELECT * FROM frame")

    def load_bronze(self, table: str, frame: pd.DataFrame, source: str) -> int:
        """Append a batch of raw records, stamped with source and load time."""
        batch = frame.astype("string").copy()
        batch["_source"] = source
        batch["_ingested_at"] = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
        self.con.execute(
            f"CREATE TABLE IF NOT EXISTS bronze.{table} AS SELECT * FROM batch LIMIT 0")
        self.con.execute(f"INSERT INTO bronze.{table} BY NAME SELECT * FROM batch")
        return len(batch)

    def write(self, qualified_name: str, frame: pd.DataFrame) -> None:
        self.con.execute(f"CREATE OR REPLACE TABLE {qualified_name} AS SELECT * FROM frame")

    def run_models(self, layer: str, only: str | None = None) -> list[str]:
        """Execute the SQL models of a layer in filename order."""
        ran = []
        models = resources.files("wqdi").joinpath("sql", layer)
        for model in sorted(models.iterdir(), key=lambda m: m.name):
            if not model.name.endswith(".sql") or (only and only not in model.name):
                continue
            self.con.execute(model.read_text(encoding="utf-8"))
            ran.append(model.name)
        return ran

    def table(self, qualified_name: str) -> pd.DataFrame:
        return self.con.execute(f"SELECT * FROM {qualified_name}").df()

    def has_table(self, schema: str, name: str) -> bool:
        return bool(self.con.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = ? AND table_name = ?", [schema, name]).fetchone()[0])

    def close(self) -> None:
        self.con.close()
