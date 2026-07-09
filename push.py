#!/usr/bin/env python3
"""Per-machine push entrypoint backed by the shared collector platform."""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from central_store import CentralStore  # noqa: E402
from scrape_data.collectors import CollectorRegistry, CursorStateStore, discover  # noqa: E402
from scrape_data.ecosystems.claude import ClaudeCollectorPipeline  # noqa: E402
from scrape_data.ecosystems.claude.sources import (  # noqa: E402
    agent_tasks,
    app_state,
    facets,
    plans,
    plugins,
    session_index,
    session_meta,
    sessions,
    settings,
)
from scrape_data.ecosystems.codex import CodexCollectorPipeline  # noqa: E402
from scrape_data.ecosystems.codex.sources import sessions as codex_sessions  # noqa: E402
from scrape_data.collectors.services import PushService  # noqa: E402

logger = logging.getLogger(__name__)

_DEFAULT_CURSOR_STATE = Path.home() / ".claude-metrics" / "push_cursor.json"
_CURSOR_STATE_ENV = "SCRAPE_DATA_CURSOR_STATE"
_DEFAULT_CODEX_CURSOR_STATE = Path.home() / ".claude-metrics" / "codex_push_cursor.json"
_CODEX_CURSOR_STATE_ENV = "SCRAPE_DATA_CODEX_CURSOR_STATE"
_MIN_GAP_ENV = "SCRAPE_DATA_MIN_PROMPT_GAP"


def _parse_since(s: str) -> datetime:
    s = s.strip()
    if s.endswith("d"):
        return datetime.now(tz=timezone.utc) - timedelta(days=int(s[:-1]))
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def _parse_gap(spec: str | None) -> timedelta:
    if not spec:
        return timedelta(hours=1)
    raw = spec.strip().lower()
    if raw in {"0", "0s", "off", "none", "false"}:
        return timedelta(0)
    match = re.fullmatch(r"(\d+)([smhd])", raw)
    if not match:
        return timedelta(hours=1)
    value = int(match.group(1))
    unit = match.group(2)
    if unit == "s":
        return timedelta(seconds=value)
    if unit == "m":
        return timedelta(minutes=value)
    if unit == "h":
        return timedelta(hours=value)
    return timedelta(days=value)


def _cursor_state_path(source: str = "claude") -> Path:
    raw = os.environ.get(_CURSOR_STATE_ENV if source == "claude" else _CODEX_CURSOR_STATE_ENV)
    if raw:
        return Path(raw).expanduser()
    return _DEFAULT_CURSOR_STATE if source == "claude" else _DEFAULT_CODEX_CURSOR_STATE


class LocalCursorStore(CursorStateStore):
    def __init__(self, path: Path | None = None, source: str = "claude"):
        super().__init__(path or _cursor_state_path(source))


def _build_registry() -> CollectorRegistry:
    registry = CollectorRegistry()
    registry.register(
        ClaudeCollectorPipeline(
            session_index_module=session_index,
            session_meta_module=session_meta,
            sessions_module=sessions,
            facets_module=facets,
            app_state_module=app_state,
            plans_module=plans,
            plugins_module=plugins,
            settings_module=settings,
            agent_tasks_module=agent_tasks,
            cursor_path=_cursor_state_path("claude"),
        )
    )
    registry.register(
        CodexCollectorPipeline(
            codex_sessions_module=codex_sessions,
            cursor_path=_cursor_state_path("codex"),
        )
    )
    return registry


def push(central_db, since: datetime, dry_run: bool, force: bool) -> dict | None:
    min_gap = _parse_gap(os.environ.get(_MIN_GAP_ENV, "1h"))
    service = PushService(
        discover_module=discover,
        store_factory=CentralStore,
        registry=_build_registry(),
    )
    return service.run(
        central_db=central_db,
        since=since,
        dry_run=dry_run,
        force=force,
        min_gap_seconds=min_gap.total_seconds(),
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    parser = argparse.ArgumentParser(description="Push local Claude/Codex data to central store")
    parser.add_argument(
        "--central",
        default=None,
        help="SQLite path or PostgreSQL URL. Defaults to POSTGRES_URL env var if set.",
    )
    parser.add_argument(
        "--since",
        default="7d",
        help="Collect sessions since this period, e.g. 7d, 30d, 90d (default: 7d)",
    )
    parser.add_argument("--force", action="store_true", help="Re-push all data")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be pushed")
    args = parser.parse_args()

    target = args.central or os.environ.get("POSTGRES_URL")
    if not target:
        logger.error("Error: provide --central <path/url> or set POSTGRES_URL env var")
        raise SystemExit(1)

    push(
        central_db=target,
        since=_parse_since(args.since),
        dry_run=args.dry_run,
        force=args.force,
    )


if __name__ == "__main__":
    main()
