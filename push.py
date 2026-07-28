#!/usr/bin/env python3
"""Deprecated — use `scrape-data push` (see scrape_data.push / scrape_data.cli).

Kept as a backward-compat shim for existing scripts and tests that still
`import push` or run `python push.py` directly. Real logic lives in
scrape_data.push; this module keeps real local copies of the handful of
names tests monkeypatch by scalar reassignment (CentralStore,
_DEFAULT_CURSOR_STATE, _DEFAULT_CODEX_CURSOR_STATE) so those overrides are
actually honored — a plain `from scrape_data.push import X` re-export would
not pick up a later `push.X = ...` reassignment.
"""

from __future__ import annotations

import sys
import warnings
from datetime import datetime
from pathlib import Path

from central_store import CentralStore  # noqa: F401  shim-local, monkeypatchable
from scrape_data.collectors import CursorStateStore, discover  # noqa: F401
from scrape_data.ecosystems.claude.sources import (  # noqa: F401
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
from scrape_data.ecosystems.codex.sources import agent_tasks as codex_agent_tasks  # noqa: F401
from scrape_data.ecosystems.codex.sources import sessions as codex_sessions  # noqa: F401
from scrape_data.push import (
    CODEX_CURSOR_STATE_ENV as _CODEX_CURSOR_STATE_ENV,
    CURSOR_STATE_ENV as _CURSOR_STATE_ENV,
    MIN_GAP_ENV as _MIN_GAP_ENV,
    parse_gap as _parse_gap,
    parse_since as _parse_since,
    push as _push_impl,
)

_DEFAULT_CURSOR_STATE = Path.home() / ".claude-metrics-prod" / "push_cursor.json"
_DEFAULT_CODEX_CURSOR_STATE = Path.home() / ".claude-metrics-prod" / "codex_push_cursor.json"


def _cursor_state_path(source: str = "claude") -> Path:
    import os

    raw = os.environ.get(_CURSOR_STATE_ENV if source == "claude" else _CODEX_CURSOR_STATE_ENV)
    if raw:
        return Path(raw).expanduser()
    return _DEFAULT_CURSOR_STATE if source == "claude" else _DEFAULT_CODEX_CURSOR_STATE


class LocalCursorStore(CursorStateStore):
    def __init__(self, path: Path | None = None, source: str = "claude"):
        super().__init__(path or _cursor_state_path(source))


def push(central_db, since: datetime, dry_run: bool, force: bool) -> dict | None:
    return _push_impl(
        central_db=central_db,
        since=since,
        dry_run=dry_run,
        force=force,
        claude_cursor_path=_cursor_state_path("claude"),
        codex_cursor_path=_cursor_state_path("codex"),
        store_factory=CentralStore,
    )


def main() -> None:
    warnings.warn(
        "python push.py is deprecated; use `scrape-data push` "
        "(or `python -m scrape_data.cli push`) instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    from scrape_data.cli import main as cli_main

    sys.argv = [sys.argv[0], "push", *sys.argv[1:]]
    cli_main()


if __name__ == "__main__":
    main()
