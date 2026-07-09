from __future__ import annotations

import argparse
import os

from scrape_data.migrate import upgrade_database


def main() -> None:
    parser = argparse.ArgumentParser(prog="scrape-data")
    subparsers = parser.add_subparsers(dest="command", required=True)

    push_parser = subparsers.add_parser("push")
    push_parser.add_argument("--central", default=None)
    push_parser.add_argument("--since", default="7d")
    push_parser.add_argument("--force", action="store_true")
    push_parser.add_argument("--dry-run", action="store_true")

    compute_parser = subparsers.add_parser("compute")
    compute_parser.add_argument("--from-store", default=None)
    compute_parser.add_argument("--since", default="7d")

    subparsers.add_parser("validate")
    migrate_parser = subparsers.add_parser("migrate")
    migrate_parser.add_argument("--database-url", default=None)
    migrate_parser.add_argument("--revision", default="head")

    args = parser.parse_args()
    if args.command == "migrate":
        database_url = args.database_url or os.environ.get("POSTGRES_URL")
        if not database_url:
            raise SystemExit("provide --database-url or set POSTGRES_URL")
        upgrade_database(database_url=database_url, revision=args.revision)
        return
    if args.command == "validate":
        raise SystemExit("validate is not wired yet")
    raise SystemExit(f"{args.command} is not wired to the legacy entrypoints yet")
