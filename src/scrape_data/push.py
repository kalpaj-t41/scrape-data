"""Push composition root — collects local Claude/Codex data and pushes it to
the central store. Wired into the `scrape-data push` console command via
scrape_data.cli.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scrape_data.collectors import (
    CollectorRegistry,
    CursorStateStore,
    IngestionApiClient,
    OutboxStore,
    discover,
)
from scrape_data.collectors.services import PushService
from scrape_data.ecosystems.claude import ClaudeCollectorPipeline
from scrape_data.ecosystems.claude.sources import (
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
from scrape_data.ecosystems.codex import CodexCollectorPipeline
from scrape_data.ecosystems.codex.sources import agent_tasks as codex_agent_tasks
from scrape_data.ecosystems.codex.sources import sessions as codex_sessions

logger = logging.getLogger(__name__)

DEFAULT_CURSOR_STATE = Path.home() / ".claude-metrics-prod" / "push_cursor.json"
CURSOR_STATE_ENV = "SCRAPE_DATA_CURSOR_STATE"
DEFAULT_CODEX_CURSOR_STATE = Path.home() / ".claude-metrics-prod" / "codex_push_cursor.json"
CODEX_CURSOR_STATE_ENV = "SCRAPE_DATA_CODEX_CURSOR_STATE"
MIN_GAP_ENV = "SCRAPE_DATA_MIN_PROMPT_GAP"
INGEST_URL_ENV = "SCRAPE_DATA_INGEST_URL"


def parse_since(s: str) -> datetime:
    s = s.strip()
    if s.endswith("d"):
        return datetime.now(tz=timezone.utc) - timedelta(days=int(s[:-1]))
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def parse_gap(spec: str | None) -> timedelta:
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


def cursor_state_path(source: str = "claude") -> Path:
    raw = os.environ.get(CURSOR_STATE_ENV if source == "claude" else CODEX_CURSOR_STATE_ENV)
    if raw:
        return Path(raw).expanduser()
    return DEFAULT_CURSOR_STATE if source == "claude" else DEFAULT_CODEX_CURSOR_STATE


class LocalCursorStore(CursorStateStore):
    def __init__(self, path: Path | None = None, source: str = "claude"):
        super().__init__(path or cursor_state_path(source))


def build_registry(
    *,
    claude_cursor_path: Path | None = None,
    codex_cursor_path: Path | None = None,
) -> CollectorRegistry:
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
            cursor_path=claude_cursor_path or cursor_state_path("claude"),
        )
    )
    registry.register(
        CodexCollectorPipeline(
            codex_sessions_module=codex_sessions,
            codex_agent_tasks_module=codex_agent_tasks,
            cursor_path=codex_cursor_path or cursor_state_path("codex"),
        )
    )
    return registry


def push(
    *,
    central_db=None,
    since: datetime,
    dry_run: bool,
    force: bool,
    claude_cursor_path: Path | None = None,
    codex_cursor_path: Path | None = None,
    store_factory=None,
) -> dict | None:
    min_gap = parse_gap(os.environ.get(MIN_GAP_ENV, "1h"))
    ingest_url = os.environ.get(INGEST_URL_ENV)
    if not ingest_url and not dry_run:
        raise RuntimeError("set SCRAPE_DATA_INGEST_URL before running scrape-data push")
    service = PushService(
        discover_module=discover,
        outbox_store=OutboxStore(),
        ingestion_client=IngestionApiClient(base_url=ingest_url or "http://127.0.0.1"),
        registry=build_registry(
            claude_cursor_path=claude_cursor_path,
            codex_cursor_path=codex_cursor_path,
        ),
    )
    return service.run(
        central_db=central_db,
        since=since,
        dry_run=dry_run,
        force=force,
        min_gap_seconds=min_gap.total_seconds(),
    )
