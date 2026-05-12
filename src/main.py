from __future__ import annotations

import argparse
import sys
from datetime import date, datetime

from .config import get_project_root, load_config
from .logger import setup_logger


def _parse_date(val: str) -> date:
    try:
        return datetime.strptime(val, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"Invalid date format: '{val}'. Expected YYYY-MM-DD."
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hibob-timewatch",
        description="HiBob-Timewatch integration: absence sync and daily attendance.",
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="sync",
        choices=["sync", "daily"],
        help="Which pipeline to run (default: sync).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without pushing changes.",
    )
    parser.add_argument(
        "--from",
        dest="from_date",
        type=_parse_date,
        default=None,
        metavar="YYYY-MM-DD",
        help="Start date for the processing range.",
    )
    parser.add_argument(
        "--to",
        dest="to_date",
        type=_parse_date,
        default=None,
        metavar="YYYY-MM-DD",
        help="End date for the processing range.",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable debug-level logging.",
    )
    parser.add_argument(
        "--config",
        default=None,
        metavar="PATH",
        help="Path to config.yaml (default: <project_root>/config.yaml).",
    )
    return parser


def _run_sync(config: dict, args: argparse.Namespace) -> int:
    from .sync_engine import SyncEngine

    engine = SyncEngine(config, dry_run=args.dry_run)
    try:
        items = engine.run(from_date=args.from_date, to_date=args.to_date)
    except Exception:
        logger.exception("Sync failed with an unexpected error")
        return 1

    if not items:
        logger.info("Nothing to sync.")
    return 0


def _run_daily(config: dict, args: argparse.Namespace) -> int:
    web_cfg = config.get("timewatch_web", {})
    if not args.dry_run and (
        not web_cfg.get("employee_number") or not web_cfg.get("password")
    ):
        logger.error(
            "Timewatch web credentials are required for the daily pipeline. "
            "Set TIMEWATCH_WEB_EMPLOYEE_NUMBER and TIMEWATCH_WEB_PASSWORD "
            "in .env (or config.yaml under timewatch_web)."
        )
        return 1

    from .daily_pipeline import DailyPipeline

    pipeline = DailyPipeline(config, dry_run=args.dry_run)
    try:
        pipeline.run(from_date=args.from_date, to_date=args.to_date)
    except Exception:
        logger.exception("Daily pipeline failed with an unexpected error")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    global logger
    parser = build_parser()
    args = parser.parse_args(argv)

    root = get_project_root()
    log_dir = root / "logs"
    logger = setup_logger(verbose=args.verbose, log_dir=log_dir)

    titles = {
        "sync": "HiBob -> Timewatch Absence Sync",
        "daily": "HiBob -> Timewatch Daily Pipeline",
    }

    logger.info("=" * 60)
    logger.info(titles.get(args.command, args.command))
    logger.info("=" * 60)

    try:
        config = load_config(args.config)
    except Exception as exc:
        logger.error("Configuration error: %s", exc)
        return 1

    if args.dry_run:
        logger.info("Mode: DRY RUN (no changes will be made)")

    if args.command == "daily":
        return _run_daily(config, args)
    return _run_sync(config, args)


# Module-level logger reference (set during main)
logger = None  # type: ignore[assignment]

if __name__ == "__main__":
    sys.exit(main())
