from __future__ import annotations

from pathlib import Path

from scrape_data.collectors.models.ingestion import DeveloperIdentity
from scrape_data.ecosystems.claude.pipeline import ClaudeCollectorPipeline


class _SessionIndexModule:
    @staticmethod
    def collect_latest_prompts(developer_map, since=None):
        return {}

    @staticmethod
    def collect(developer_map, since=None):
        return [
            {
                "session_id": "S_NEW",
                "developer_key": "D1",
                "claude_dir": "/home/dev/.claude",
                "account_type": "primary",
                "project_path": "/repo",
                "start_time": "2026-07-21T09:00:00+00:00",
                "start_dt": None,
                "week": "2026-W30",
                "date": "2026-07-21",
                "duration_minutes": 1,
                "user_message_count": 1,
                "assistant_message_count": 1,
                "tool_counts": {},
                "languages": {},
                "lines_added": 0,
                "lines_removed": 0,
                "files_modified": 0,
                "git_commits": 0,
                "git_pushes": 0,
                "first_prompt": "hello",
                "user_interruptions": 0,
                "user_response_times": [],
                "tool_errors": 0,
                "uses_task_agent": False,
                "uses_mcp": False,
                "uses_web_search": False,
                "uses_web_fetch": False,
                "input_tokens": 0,
                "output_tokens": 0,
                "source": "jsonl",
                "last_prompt_ts": None,
            }
        ]

    @staticmethod
    def merge_jsonl_primary(jsonl, telemetry):
        return list(jsonl) + list(telemetry)


class _SessionMetaModule:
    @staticmethod
    def collect(developer_map, since=None):
        return [
            {
                "session_id": "S_NEW",
                "developer_key": "D1",
                "claude_dir": "/home/dev/.claude",
                "account_type": "primary",
                "project_path": "/repo",
                "start_time": "2026-07-21T09:00:00+00:00",
                "start_dt": None,
                "week": "2026-W30",
                "date": "2026-07-21",
                "duration_minutes": 1,
                "user_message_count": 1,
                "assistant_message_count": 1,
                "tool_counts": {},
                "languages": {},
                "lines_added": 0,
                "lines_removed": 0,
                "files_modified": 0,
                "git_commits": 0,
                "git_pushes": 0,
                "first_prompt": "hello",
                "user_interruptions": 0,
                "user_response_times": [],
                "tool_errors": 0,
                "uses_task_agent": False,
                "uses_mcp": False,
                "uses_web_search": False,
                "uses_web_fetch": False,
                "input_tokens": 0,
                "output_tokens": 0,
            }
        ]


class _SessionsModule:
    @staticmethod
    def collect(developer_map, since=None):
        return [
            {
                "session_id": "S_NEW",
                "event_type": "turn",
                "user_ts": "2026-07-21T09:00:00+00:00",
            }
        ]

    @staticmethod
    def collect_segments(developer_map, since=None):
        return [
            {
                "session_id": "S_NEW",
                "start_ts": "2026-07-21T09:00:00+00:00",
                "end_ts": "2026-07-21T09:00:05+00:00",
            }
        ]


class _EmptyModule:
    @staticmethod
    def collect(*args, **kwargs):
        return {}


def test_claude_pipeline_selects_new_session_missing_from_cursor_state():
    pipeline = ClaudeCollectorPipeline(
        session_index_module=_SessionIndexModule(),
        session_meta_module=_SessionMetaModule(),
        sessions_module=_SessionsModule(),
        facets_module=_EmptyModule(),
        app_state_module=_EmptyModule(),
        plans_module=_EmptyModule(),
        plugins_module=_EmptyModule(),
        settings_module=_EmptyModule(),
        agent_tasks_module=_EmptyModule(),
        cursor_path=Path("/tmp/push_cursor.json"),
    )

    payload, cursor_state = pipeline.collect(
        developers=[
            DeveloperIdentity(
                developer_key="D1",
                name="dev",
                email="dev@example.com",
                machine_serial_id="SERIAL-1",
                claude_dirs=["/home/dev/.claude"],
                codex_dirs=[],
            )
        ],
        since=None,
        force=False,
        stored_cursors={},
        min_gap_seconds=1800,
    )

    assert cursor_state.selected_session_ids == {"S_NEW"}
    assert [meta["session_id"] for meta in payload.session_metas] == ["S_NEW", "S_NEW"]
    assert [event["session_id"] for event in payload.turn_events] == ["S_NEW"]
    assert [segment["session_id"] for segment in payload.busy_segments] == ["S_NEW"]


def test_claude_pipeline_keeps_agent_tasks_when_jsonl_uses_message_session_id():
    class _SessionIndexModuleWithMessageId(_SessionIndexModule):
        @staticmethod
        def collect_latest_prompts(developer_map, since=None):
            return {"MSG_SID": "2026-07-21T09:00:00+00:00"}

        @staticmethod
        def collect(developer_map, since=None):
            return [
                {
                    "session_id": "MSG_SID",
                    "developer_key": "D1",
                    "claude_dir": "/home/dev/.claude",
                    "account_type": "primary",
                    "project_path": "/repo",
                    "start_time": "2026-07-21T09:00:00+00:00",
                    "start_dt": None,
                    "week": "2026-W30",
                    "date": "2026-07-21",
                    "duration_minutes": 1,
                    "user_message_count": 1,
                    "assistant_message_count": 1,
                    "tool_counts": {},
                    "languages": {},
                    "lines_added": 0,
                    "lines_removed": 0,
                    "files_modified": 0,
                    "git_commits": 0,
                    "git_pushes": 0,
                    "first_prompt": "hello",
                    "user_interruptions": 0,
                    "user_response_times": [],
                    "tool_errors": 0,
                    "uses_task_agent": False,
                    "uses_mcp": False,
                    "uses_web_search": False,
                    "uses_web_fetch": False,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "source": "jsonl",
                    "last_prompt_ts": None,
                }
            ]

    class _AgentTasksModule:
        @staticmethod
        def collect(*args, **kwargs):
            return {
                "MSG_SID": {
                    "session_id": "MSG_SID",
                    "developer_key": "D1",
                    "ai_title": "title",
                    "agent_names": ["worker"],
                    "tasks": [],
                    "background_tasks": [],
                }
            }

    pipeline = ClaudeCollectorPipeline(
        session_index_module=_SessionIndexModuleWithMessageId(),
        session_meta_module=_EmptyModule(),
        sessions_module=_SessionsModule(),
        facets_module=_EmptyModule(),
        app_state_module=_EmptyModule(),
        plans_module=_EmptyModule(),
        plugins_module=_EmptyModule(),
        settings_module=_EmptyModule(),
        agent_tasks_module=_AgentTasksModule(),
        cursor_path=Path("/tmp/push_cursor.json"),
    )

    payload, cursor_state = pipeline.collect(
        developers=[
            DeveloperIdentity(
                developer_key="D1",
                name="dev",
                email="dev@example.com",
                machine_serial_id="SERIAL-1",
                claude_dirs=["/home/dev/.claude"],
                codex_dirs=[],
            )
        ],
        since=None,
        force=False,
        stored_cursors={},
        min_gap_seconds=1800,
    )

    assert cursor_state.selected_session_ids == {"MSG_SID"}
    assert payload.agent_tasks["MSG_SID"]["session_id"] == "MSG_SID"
