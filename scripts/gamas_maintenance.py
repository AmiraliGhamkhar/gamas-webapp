"""Scheduled transport-neutral initialization and maintenance entry point."""
from __future__ import annotations
import argparse
import asyncio

from gamas_bot.config import from_web_env
from gamas_bot.logging_config import configure_logging
from gamas_bot.maintenance import maintenance_cli


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-explore", action="store_true", help="idempotently seed curated Explore questions")
    parser.add_argument("--maintenance", action="store_true", help="run retention and SQLite maintenance")
    args = parser.parse_args()
    configure_logging()
    settings = from_web_env()
    configure_logging(settings)
    result = asyncio.run(maintenance_cli(settings, seed=args.seed_explore, optimize=True))
    print(result)


if __name__ == "__main__":
    main()
