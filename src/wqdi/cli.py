"""Command line interface: ``wqdi run``, ``wqdi rebuild`` and ``wqdi backtest``."""

from __future__ import annotations

import argparse
import json

from . import pipeline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wqdi", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="pull live data and build the warehouse")
    where = run.add_mutually_exclusive_group(required=True)
    where.add_argument("--state", help="two-letter state code, e.g. TX")
    where.add_argument("--sites", nargs="+", help="USGS site numbers")
    run.add_argument("--days", type=int, default=7, help="days of history (default 7)")
    run.add_argument("--db", default="warehouse.duckdb")
    run.add_argument("--out", default="output")
    run.add_argument("--no-systems", action="store_true",
                     help="skip EPA drinking-water system records")

    again = sub.add_parser("rebuild", help="recompute silver, gold and exports from bronze")
    again.add_argument("--db", default="warehouse.duckdb")
    again.add_argument("--out", default="output")

    back = sub.add_parser("backtest", help="measure gap-filling error on an existing warehouse")
    back.add_argument("--db", default="warehouse.duckdb")
    back.add_argument("--trials", type=int, default=3)
    back.add_argument("--seed", type=int, default=0)

    args = parser.parse_args(argv)
    if args.command == "run":
        summary = pipeline.run(state=args.state, sites=args.sites, days=args.days,
                               db_path=args.db, out_dir=args.out,
                               include_systems=not args.no_systems)
        print(json.dumps(summary, indent=2))
    elif args.command == "rebuild":
        print(json.dumps(pipeline.rebuild(args.db, args.out), indent=2))
    else:
        result = pipeline.run_backtest(args.db, trials=args.trials, seed=args.seed)
        print(result.to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
