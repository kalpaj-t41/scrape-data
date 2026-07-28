import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scrape_data.ecosystems.codex.sources import sessions as codex_sessions  # noqa: E402
from scrape_data.central_store import _CREATE_TABLES  # noqa: E402
from central_store import CentralStore  # noqa: E402


def _write_session(base: Path, rel_path: str, session_id: str, prompt: str) -> None:
    path = base / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    records = [
        {
            "timestamp": "2026-06-08T10:00:00Z",
            "type": "session_meta",
            "payload": {"id": session_id, "timestamp": "2026-06-08T10:00:00Z", "cwd": "/tmp/project"},
        },
        {
            "timestamp": "2026-06-08T10:00:01Z",
            "type": "event_msg",
            "payload": {"type": "user_message", "message": prompt},
        },
        {
            "timestamp": "2026-06-08T10:00:02Z",
            "type": "event_msg",
            "payload": {"type": "agent_message", "message": "done", "phase": "final_answer"},
        },
    ]
    path.write_text("".join(json.dumps(record) + "\n" for record in records))


def test_collect_ignores_broken_codex_roots(tmp_path: Path):
    home = tmp_path / "home"
    _write_session(home, ".codex/sessions/2026/06/08/live-overlap.jsonl", "OVERLAP", "live copy")
    _write_session(
        home,
        ".codex.broken.20260608_152723/sessions/2026/06/08/broken-overlap.jsonl",
        "OVERLAP",
        "broken copy",
    )
    _write_session(
        home,
        ".codex.broken.20260608_152723/sessions/2026/06/07/broken-only.jsonl",
        "BROKEN_ONLY",
        "broken only",
    )

    raw = codex_sessions.collect(
        developer_map=[],
        processed_sessions=set(),
        since=datetime(2026, 6, 1, tzinfo=timezone.utc),
        home=home,
    )

    metas = {meta["session_id"]: meta for meta in raw["session_metas"]}
    assert set(metas) == {"OVERLAP"}
    assert metas["OVERLAP"]["claude_dir"] == str(home / ".codex")
    assert metas["OVERLAP"]["codex_dir"] == str(home / ".codex")
    assert len([turn for turn in raw["turn_events"] if turn["session_id"] == "OVERLAP"]) == 1
    assert "BROKEN_ONLY" not in {turn["session_id"] for turn in raw["turn_events"]}


def test_sqlite_store_persists_codex_dir_in_existing_claude_dir_column(tmp_path: Path):
    db_path = tmp_path / "codex.db"
    conn = sqlite3.connect(db_path)
    try:
        for stmt in _CREATE_TABLES.strip().split(";"):
            if stmt.strip():
                conn.execute(stmt)
        conn.commit()
    finally:
        conn.close()

    store = CentralStore(str(db_path))
    try:
        store.push(
            {
                "session_metas": [
                    {
                        "session_id": "C1",
                        "developer_key": "D1",
                        "codex_dir": "/home/dev/.codex",
                        "source": "codex",
                    }
                ]
            },
            force=True,
        )
    finally:
        store.close()

    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT claude_dir FROM session_metas WHERE session_id = ?",
            ("C1",),
        ).fetchone()
    finally:
        conn.close()

    assert row == ("/home/dev/.codex",)
