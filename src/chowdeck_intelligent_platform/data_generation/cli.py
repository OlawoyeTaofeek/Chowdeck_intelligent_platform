"""Command line entry point for synthetic data generation.

    python -m chowdeck_intelligent_platform.data_generation.cli --profile small
    python -m chowdeck_intelligent_platform.data_generation.cli --profile small --until-batch 4
    python -m chowdeck_intelligent_platform.data_generation.cli --profile small --fresh
    python -m chowdeck_intelligent_platform.data_generation.cli --profile small --dry-run

Without --fresh a run resumes where the state file says it stopped, so
running it again after --until-batch 4 loads batches 5, 6, ... (incremental).
"""

from __future__ import annotations

import argparse
import sys

from ..databases.database import get_database_settings
from .config import Profile, load_config
from .generator import GenerationError, run
from .validation import DataValidationError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chowdeck-generate",
        description="Generate synthetic Chowdeck source data and load it into PostgreSQL.",
    )
    parser.add_argument(
        "--profile",
        choices=[p.value for p in Profile],
        default=None,
        help="Volume profile (default: CHOWDECK_GEN_PROFILE or 'small').",
    )
    parser.add_argument("--seed", type=int, default=None, help="Random seed (default 42).")
    parser.add_argument(
        "--until-batch",
        type=int,
        default=None,
        metavar="N",
        help="Stop after time batch N (load the source incrementally). Default: all batches.",
    )
    parser.add_argument(
        "--next",
        type=int,
        default=None,
        metavar="N",
        dest="next_batches",
        help="Load the next N time batches after the ones already loaded (for schedulers).",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Empty the 19 app tables and the state file, then start a new run.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate and validate in memory only; nothing is written to the database.",
    )
    parser.add_argument(
        "--no-validate",
        action="store_true",
        help="Skip Python-side validation (the database constraints still apply).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    overrides = {"validate_records": False} if args.no_validate else {}
    config = load_config(args.profile, seed=args.seed, **overrides)

    settings = get_database_settings()
    summary = config.summary()
    print(
        f"Profile {summary['profile']} | seed {summary['seed']} | {summary['start']} -> "
        f"{summary['end']} | {summary['batches']} batches x {summary['days_per_batch']} days | "
        f"markets {', '.join(summary['countries'])}"
    )
    print("Target: " + ("dry run (no database)" if args.dry_run else settings.safe_dsn))

    try:
        totals = run(
            config,
            dsn=None if args.dry_run else settings.dsn,
            fresh=args.fresh,
            until_batch=args.until_batch,
            next_batches=args.next_batches,
            dry_run=args.dry_run,
        )
    except DataValidationError as exc:
        print(f"Validation failed, nothing from this batch was written:\n{exc}", file=sys.stderr)
        return 2
    except GenerationError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print("\nRows generated so far:")
    width = max(len(name) for name in totals)
    for name, count in totals.items():
        print(f"  {name:<{width}}  {count:>10,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
