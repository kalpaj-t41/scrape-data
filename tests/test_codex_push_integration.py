import tempfile
from pathlib import Path

import push


class _FakeStore:
    last_raw = None
    upserted_developers = None

    def __init__(self, _central_db):
        self.closed = False

    def stats(self):
        return {
            "session_metas": 0,
            "turn_events": 0,
            "facets": 0,
            "app_state": 0,
            "plans": 0,
            "agent_tasks": 0,
            "background_tasks": 0,
            "busy_segments": 0,
            "developers": 0,
            "backend": "sqlite",
        }

    def upsert_developers(self, developer_map):
        _FakeStore.upserted_developers = developer_map
        return 1

    def push(self, raw, force=False):
        _FakeStore.last_raw = raw
        return {
            "session_metas": len(raw["session_metas"]),
            "turn_events": len(raw["turn_events"]),
            "busy_segments": len(raw["busy_segments"]),
            "facets": 0,
            "app_state": 0,
            "plans": 0,
            "agent_tasks": 0,
            "background_tasks": 0,
        }

    def close(self):
        self.closed = True


def test_push_includes_codex_sessions_in_cursor_selection(monkeypatch):
    with tempfile.TemporaryDirectory() as tmpdir:
        claude_cursor_path = Path(tmpdir) / "push_cursor.json"
        codex_cursor_path = Path(tmpdir) / "codex_push_cursor.json"

        monkeypatch.setattr(push, "CentralStore", _FakeStore)
        monkeypatch.setenv("SCRAPE_DATA_INGEST_URL", "https://ingest.example.com")
        monkeypatch.setenv("SCRAPE_DATA_OUTBOX_DIR", str(Path(tmpdir) / "outbox"))
        monkeypatch.setattr(push.discover, "build_developer_map", lambda: [
            {
                "developer_key": "D1",
                "name": "dev",
                "email": "dev@example.com",
                "claude_dirs": ["/home/dev/.claude"],
                "codex_dirs": [],
            }
        ])
        monkeypatch.setattr(push.session_index, "collect_latest_prompts", lambda developer_map, since=None: {})
        monkeypatch.setattr(push.session_meta, "collect", lambda developer_map, since=None: [])
        monkeypatch.setattr(push.session_index, "collect", lambda developer_map, since=None: [])
        monkeypatch.setattr(push.session_index, "merge_jsonl_primary", lambda jsonl, telemetry: list(jsonl) + list(telemetry))
        monkeypatch.setattr(push.sessions, "collect", lambda developer_map, since=None: [])
        monkeypatch.setattr(push.sessions, "collect_segments", lambda developer_map, since=None: [])
        monkeypatch.setattr(push.facets, "collect", lambda developer_map: {})
        monkeypatch.setattr(push.app_state, "collect", lambda developer_map: {})
        monkeypatch.setattr(push.plans, "collect", lambda developer_map: {})
        monkeypatch.setattr(push.agent_tasks, "collect", lambda developer_map, since=None: {})
        monkeypatch.setattr(push.codex_agent_tasks, "collect", lambda developer_map, since=None: {})
        monkeypatch.setattr(push.plugins, "collect", lambda developer_map: {})
        monkeypatch.setattr(push.settings, "collect", lambda developer_map: {})

        monkeypatch.setattr(push.codex_sessions, "find_codex_dirs", lambda home=None: [Path("/home/dev/.codex")])
        monkeypatch.setattr(push.codex_sessions, "augment_developer_map", lambda developer_map, home=None: developer_map)

        def _send_ingestion(self, envelope):
            _FakeStore.last_raw = envelope.body["payload"]
            return type(
                "_Response",
                (),
                {
                    "cursor_safe": True,
                    "inserted": {
                        "session_metas": 1,
                        "turn_events": 1,
                        "busy_segments": 1,
                    },
                },
            )()

        monkeypatch.setattr(
            "scrape_data.push.IngestionApiClient.send",
            _send_ingestion,
        )
        monkeypatch.setattr(
            push.codex_sessions,
            "collect",
            lambda developer_map, processed_sessions=None, since=None, home=None: {
                "session_metas": [
                    {
                        "session_id": "C1",
                        "developer_key": "D1",
                        "codex_dir": "/home/dev/.codex",
                        "account_type": "codex",
                        "source": "codex",
                        "last_prompt_ts": "2026-07-07T10:00:00+00:00",
                    }
                ],
                "turn_events": [
                    {
                        "session_id": "C1",
                        "developer_key": "D1",
                        "user_ts": "2026-07-07T10:00:00+00:00",
                        "assistant_ts": "2026-07-07T10:00:05+00:00",
                        "tool_uses": ["exec_command"],
                    }
                ],
                "busy_segments": [
                    {
                        "session_id": "C1",
                        "developer_key": "D1",
                        "start_ts": "2026-07-07T10:00:00+00:00",
                        "end_ts": "2026-07-07T10:00:05+00:00",
                        "is_sidechain": False,
                    }
                ],
            },
        )

        original_cursor_path = push._DEFAULT_CURSOR_STATE
        original_codex_cursor_path = push._DEFAULT_CODEX_CURSOR_STATE
        try:
            push._DEFAULT_CURSOR_STATE = claude_cursor_path
            push._DEFAULT_CODEX_CURSOR_STATE = codex_cursor_path
            push.push("central.db", push._parse_since("90d"), dry_run=False, force=False)
        finally:
            push._DEFAULT_CURSOR_STATE = original_cursor_path
            push._DEFAULT_CODEX_CURSOR_STATE = original_codex_cursor_path

        assert _FakeStore.last_raw is not None
        assert [meta["session_id"] for meta in _FakeStore.last_raw["session_metas"]] == ["C1"]
        assert [event["session_id"] for event in _FakeStore.last_raw["turn_events"]] == ["C1"]
        assert [seg["session_id"] for seg in _FakeStore.last_raw["busy_segments"]] == ["C1"]

        assert push.LocalCursorStore(claude_cursor_path).session_cursors() == {}
        reloaded = push.LocalCursorStore(codex_cursor_path)
        assert reloaded.session_cursors()["C1"] == "2026-07-07T10:00:00+00:00"
