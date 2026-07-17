from __future__ import annotations

import argparse
import logging
import os

from scrape_data.collectors.machine_identity import get_machine_identity
from scrape_data.migrate import upgrade_database
from scrape_data.validate import main as validate_main


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    parser = argparse.ArgumentParser(prog="scrape-data")
    subparsers = parser.add_subparsers(dest="command", required=True)

    push_parser = subparsers.add_parser("push")
    push_parser.add_argument("--ingest-url", default=None)
    push_parser.add_argument("--since", default="7d")
    push_parser.add_argument("--force", action="store_true")
    push_parser.add_argument("--dry-run", action="store_true")

    validate_parser = subparsers.add_parser("validate")
    validate_parser.add_argument("--since", default=None)
    validate_parser.add_argument("--from-store", default=None, metavar="DSN")
    migrate_parser = subparsers.add_parser("migrate")
    migrate_parser.add_argument("--database-url", default=None)
    migrate_parser.add_argument("--revision", default="head")
    subparsers.add_parser("ensure-machine-identity")

    args = parser.parse_args()
    if args.command == "migrate":
        database_url = args.database_url or os.environ.get("POSTGRES_URL")
        if not database_url:
            raise SystemExit("provide --database-url or set POSTGRES_URL")
        upgrade_database(database_url=database_url, revision=args.revision)
        return
    if args.command == "push":
        from scrape_data.push import parse_since, push as run_push

        if args.ingest_url:
            os.environ["SCRAPE_DATA_INGEST_URL"] = args.ingest_url
        target = os.environ.get("SCRAPE_DATA_INGEST_URL")
        if not target and not args.dry_run:
            raise SystemExit("provide --ingest-url <url> or set SCRAPE_DATA_INGEST_URL")
        run_push(
            central_db=None,
            since=parse_since(args.since),
            dry_run=args.dry_run,
            force=args.force,
        )
        return
    if args.command == "ensure-machine-identity":
        identity = get_machine_identity(allow_create=True)
        if not identity or not identity.get("serial"):
            raise SystemExit("machine serial id unavailable")
        return
    if args.command == "validate":
        raise SystemExit(validate_main([
            *([] if args.since is None else ["--since", args.since]),
            *([] if args.from_store is None else ["--from-store", args.from_store]),
        ]))
    raise SystemExit(f"{args.command} is not wired to the legacy entrypoints yet")


if __name__ == "__main__":
    main()
