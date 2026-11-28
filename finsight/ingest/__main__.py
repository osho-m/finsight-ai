"""Command line: python -m finsight.ingest [--tickers AAPL,MSFT] [--sources prices,news] [--export-snapshot]"""

import argparse
import logging
import sys

from finsight import config, db, snapshot
from finsight.ingest import pipeline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m finsight.ingest", description=__doc__)
    parser.add_argument("--tickers", help="Comma-separated tickers. Default: FINSIGHT_WATCHLIST or the built-in list.")
    parser.add_argument(
        "--sources",
        default=",".join(pipeline.SOURCES),
        help=f"Comma-separated subset of: {', '.join(pipeline.SOURCES)}",
    )
    parser.add_argument("--export-snapshot", action="store_true", help="Write data/snapshot/*.csv after ingesting.")
    parser.add_argument("--load-snapshot", action="store_true", help="Only load data/snapshot/*.csv into the database.")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")
    engine = db.get_engine()

    if args.load_snapshot:
        print(snapshot.load_snapshot(engine))
        return 0

    tickers = [t.strip().upper() for t in args.tickers.split(",")] if args.tickers else config.watchlist()
    sources = tuple(s.strip() for s in args.sources.split(",") if s.strip())
    unknown = set(sources) - set(pipeline.SOURCES)
    if unknown:
        parser.error(f"unknown sources: {', '.join(sorted(unknown))}")

    if config.sec_user_agent() == config.DEFAULT_SEC_USER_AGENT and {"sec", "filings"} & set(sources):
        print("warning: SEC_USER_AGENT is not set; SEC asks for 'Your Name your@email' here.", file=sys.stderr)

    report = pipeline.run(engine, tickers, sources)
    print("rows:", report.rows)
    for error in report.errors:
        print("error:", error, file=sys.stderr)

    if args.export_snapshot:
        print("snapshot:", snapshot.export_snapshot(engine))
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
