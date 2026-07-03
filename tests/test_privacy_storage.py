import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from central_store import CentralStore  # noqa: E402
from collectors.agent_tasks import _process_jsonl as process_agent_jsonl  # noqa: E402
from collectors.privacy import protect_ai_title  # noqa: E402
from collectors.sessions import _process_jsonl as process_session_jsonl  # noqa: E402


def _write_jsonl(path: Path, messages: list[dict]) -> None:
    path.write_text("".join(json.dumps(msg) + "\n" for msg in messages))


class PrivacyStorageTests(unittest.TestCase):
    def test_turn_events_do_not_include_prompt_text(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "session.jsonl"
            _write_jsonl(path, [
                {"type": "user", "timestamp": "2026-07-01T10:00:00Z", "message": {"content": "secret prompt"}},
                {"type": "assistant", "timestamp": "2026-07-01T10:00:05Z", "message": {"content": []}},
            ])
            events = process_session_jsonl(path, "dev1")
        self.assertEqual(len(events), 1)
        self.assertNotIn("prompt_text", events[0])

    def test_ai_title_is_protected_in_collector_output(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "session.jsonl"
            _write_jsonl(path, [
                {"type": "ai-title", "timestamp": "2026-07-01T10:00:00Z", "aiTitle": "Fix login issue"},
            ])
            data = process_agent_jsonl(path, "dev1")
        self.assertEqual(data["ai_title"], protect_ai_title("Fix login issue"))
        self.assertTrue(data["ai_title"].startswith("enc:"))

    def test_fresh_sqlite_store_omits_prompt_columns_and_protects_title(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "central.db"
            store = CentralStore(db_path)
            store.push({
                "session_metas": [{
                    "session_id": "s1",
                    "developer_key": "dev1",
                    "week": "2026-W27",
                    "date": "2026-07-01",
                    "source": "jsonl",
                    "ai_title": "Fix login issue",
                    "last_prompt_ts": "2026-07-01T10:00:00+00:00",
                    "tool_counts": {},
                    "languages": {},
                    "user_response_times": [],
                    "agent_names": [],
                }],
                "turn_events": [{
                    "session_id": "s1",
                    "developer_key": "dev1",
                    "event_type": "turn",
                    "user_ts": "2026-07-01T10:00:00+00:00",
                    "assistant_ts": "2026-07-01T10:00:05+00:00",
                    "tool_uses": [],
                }],
            })
            raw = store.pull_raw()
            conn = sqlite3.connect(str(db_path))
            sm_cols = {row[1] for row in conn.execute("PRAGMA table_info(session_metas)")}
            te_cols = {row[1] for row in conn.execute("PRAGMA table_info(turn_events)")}
            ai_title = conn.execute(
                "SELECT ai_title FROM session_metas WHERE session_id = ?",
                ("s1",),
            ).fetchone()[0]
            conn.close()
            store.close()

        self.assertNotIn("first_prompt", sm_cols)
        self.assertNotIn("prompt_text", te_cols)
        self.assertEqual(ai_title, protect_ai_title("Fix login issue"))
        self.assertNotIn("first_prompt", raw["session_metas"][0])
        self.assertNotIn("prompt_text", raw["turn_events"][0])
        self.assertEqual(raw["session_metas"][0]["ai_title"], ai_title)

    def test_sqlite_migration_drops_old_columns_and_protects_existing_title(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "central.db"
            conn = sqlite3.connect(str(db_path))
            conn.execute("""
                CREATE TABLE session_metas (
                    session_id TEXT PRIMARY KEY,
                    developer_key TEXT NOT NULL,
                    week TEXT,
                    date TEXT,
                    pushed_at TEXT NOT NULL,
                    claude_dir TEXT,
                    account_type TEXT,
                    project_path TEXT,
                    git_org TEXT,
                    git_project TEXT,
                    team TEXT,
                    source TEXT,
                    start_time TEXT,
                    start_dt TEXT,
                    duration_minutes REAL,
                    user_message_count INTEGER DEFAULT 0,
                    assistant_message_count INTEGER DEFAULT 0,
                    input_tokens INTEGER DEFAULT 0,
                    output_tokens INTEGER DEFAULT 0,
                    lines_added INTEGER DEFAULT 0,
                    lines_removed INTEGER DEFAULT 0,
                    files_modified INTEGER DEFAULT 0,
                    git_commits INTEGER DEFAULT 0,
                    git_pushes INTEGER DEFAULT 0,
                    tool_errors INTEGER DEFAULT 0,
                    user_interruptions INTEGER DEFAULT 0,
                    uses_task_agent INTEGER DEFAULT 0,
                    uses_mcp INTEGER DEFAULT 0,
                    uses_web_search INTEGER DEFAULT 0,
                    uses_web_fetch INTEGER DEFAULT 0,
                    first_prompt TEXT,
                    last_prompt_ts TEXT,
                    ai_title TEXT,
                    tool_counts TEXT DEFAULT '{}',
                    languages TEXT DEFAULT '{}',
                    user_response_times TEXT DEFAULT '[]',
                    agent_names TEXT DEFAULT '[]'
                )
            """)
            conn.execute("""
                CREATE TABLE turn_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    developer_key TEXT,
                    pushed_at TEXT NOT NULL,
                    event_type TEXT DEFAULT 'turn',
                    user_ts TEXT,
                    assistant_ts TEXT,
                    agent_ms REAL,
                    is_sidechain INTEGER DEFAULT 0,
                    permission_mode TEXT,
                    tool_uses TEXT DEFAULT '[]',
                    agent_colors_in_session INTEGER DEFAULT 0,
                    command TEXT,
                    prompt_text TEXT
                )
            """)
            conn.execute(
                "INSERT INTO session_metas VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    "s1", "dev1", "2026-W27", "2026-07-01", "2026-07-01T00:00:00+00:00",
                    None, None, None, None, None, None, "jsonl", None, None, 0,
                    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
                    "secret prompt", "2026-07-01T10:00:00+00:00", "Fix login issue",
                    "{}", "{}", "[]", "[]",
                ),
            )
            conn.execute(
                "INSERT INTO turn_events (session_id, developer_key, pushed_at, prompt_text) VALUES (?,?,?,?)",
                ("s1", "dev1", "2026-07-01T00:00:00+00:00", "secret prompt"),
            )
            conn.commit()
            conn.close()

            store = CentralStore(db_path)
            conn = sqlite3.connect(str(db_path))
            sm_cols = {row[1] for row in conn.execute("PRAGMA table_info(session_metas)")}
            te_cols = {row[1] for row in conn.execute("PRAGMA table_info(turn_events)")}
            ai_title = conn.execute(
                "SELECT ai_title FROM session_metas WHERE session_id = ?",
                ("s1",),
            ).fetchone()[0]
            conn.close()
            store.close()

        self.assertNotIn("first_prompt", sm_cols)
        self.assertNotIn("prompt_text", te_cols)
        self.assertEqual(ai_title, protect_ai_title("Fix login issue"))


if __name__ == "__main__":
    unittest.main()
