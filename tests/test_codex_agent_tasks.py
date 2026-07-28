import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scrape_data.collectors.models.ingestion import DeveloperIdentity  # noqa: E402
from scrape_data.ecosystems.codex.pipeline import CodexCollectorPipeline  # noqa: E402
from scrape_data.ecosystems.codex.sources import agent_tasks as codex_agent_tasks  # noqa: E402


def _write_codex_session(base: Path, rel_path: str, records: list[dict]) -> Path:
    path = base / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    return path


def test_codex_agent_tasks_collects_spawn_call_and_output(tmp_path: Path):
    home = tmp_path / "home"
    _write_codex_session(
        home,
        ".codex/sessions/2026/07/03/parent.jsonl",
        [
            {
                "timestamp": "2026-07-03T10:00:00Z",
                "type": "session_meta",
                "payload": {"id": "PARENT1", "timestamp": "2026-07-03T10:00:00Z"},
            },
            {
                "timestamp": "2026-07-03T10:00:01Z",
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "namespace": "multi_agent_v1",
                    "name": "spawn_agent",
                    "call_id": "CALL1",
                    "arguments": json.dumps({"message": "Implement Codex task collection"}),
                },
            },
            {
                "timestamp": "2026-07-03T10:00:02Z",
                "type": "response_item",
                "payload": {
                    "type": "function_call_output",
                    "call_id": "CALL1",
                    "output": json.dumps({"agent_id": "SUB1", "nickname": "worker"}),
                },
            },
        ],
    )

    raw = codex_agent_tasks.collect([], home=home)
    task_data = raw["PARENT1"]
    task = task_data["tasks"][0]

    assert task_data["session_id"] == "PARENT1"
    assert task_data["agent_names"] == ["worker"]
    assert task["task_id"] == "SUB1"
    assert task["agent_name"] == "worker"
    assert task["task_description"] == "Implement Codex task collection"
    assert task["status"] == "started"
    assert task["enqueued_at"] == "2026-07-03T10:00:01+00:00"
    assert task["week"] == "2026-W27"


def test_codex_agent_tasks_uses_subagent_completion_to_mark_completed(tmp_path: Path):
    home = tmp_path / "home"
    _write_codex_session(
        home,
        ".codex/sessions/2026/07/03/parent.jsonl",
        [
            {
                "timestamp": "2026-07-03T10:00:00Z",
                "type": "session_meta",
                "payload": {"id": "PARENT1", "timestamp": "2026-07-03T10:00:00Z"},
            },
            {
                "timestamp": "2026-07-03T10:00:01Z",
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "namespace": "multi_agent_v1",
                    "name": "spawn_agent",
                    "call_id": "CALL1",
                    "arguments": json.dumps({"message": "Run analysis"}),
                },
            },
            {
                "timestamp": "2026-07-03T10:00:02Z",
                "type": "response_item",
                "payload": {
                    "type": "function_call_output",
                    "call_id": "CALL1",
                    "output": json.dumps({"agent_id": "SUB1", "nickname": "researcher"}),
                },
            },
        ],
    )
    _write_codex_session(
        home,
        ".codex/sessions/2026/07/03/subagent.jsonl",
        [
            {
                "timestamp": "2026-07-03T10:00:03Z",
                "type": "session_meta",
                "payload": {
                    "id": "SUB1",
                    "thread_source": "subagent",
                    "parent_thread_id": "PARENT1",
                    "agent_nickname": "researcher",
                },
            },
            {
                "timestamp": "2026-07-03T10:00:04Z",
                "type": "event_msg",
                "payload": {"type": "agent_message", "message": "finished"},
            },
            {
                "timestamp": "2026-07-03T10:00:05Z",
                "type": "event_msg",
                "payload": {
                    "type": "task_complete",
                    "started_at": "2026-07-03T10:00:03Z",
                    "completed_at": "2026-07-03T10:00:05Z",
                    "duration_ms": 2000,
                    "time_to_first_token_ms": 400,
                },
            },
        ],
    )

    task = codex_agent_tasks.collect([], home=home)["PARENT1"]["tasks"][0]

    assert task["status"] == "completed"
    assert task["duration_ms"] == 2000
    assert task["time_to_first_token_ms"] == 400
    assert task["last_agent_message"] == "finished"


def test_codex_pipeline_returns_agent_tasks_for_selected_sessions():
    class _SessionsModule:
        @staticmethod
        def augment_developer_map(developer_map, home=None):
            return developer_map

        @staticmethod
        def find_codex_dirs(home=None):
            return [Path("/home/dev/.codex")]

        @staticmethod
        def collect(developer_map, since=None):
            return {
                "session_metas": [
                    {
                        "session_id": "PARENT1",
                        "developer_key": "D1",
                        "last_prompt_ts": "2026-07-03T10:00:00+00:00",
                    },
                ],
                "turn_events": [],
                "busy_segments": [],
            }

    class _AgentTasksModule:
        @staticmethod
        def collect(developer_map, since=None):
            return {
                "PARENT1": {
                    "session_id": "PARENT1",
                    "developer_key": "D1",
                    "ai_title": None,
                    "agent_names": ["worker"],
                    "tasks": [{"agent_name": "worker"}],
                    "background_tasks": [],
                },
                "SKIP1": {
                    "session_id": "SKIP1",
                    "developer_key": "D1",
                    "ai_title": None,
                    "agent_names": ["worker"],
                    "tasks": [{"agent_name": "worker"}],
                    "background_tasks": [],
                },
            }

    pipeline = CodexCollectorPipeline(
        codex_sessions_module=_SessionsModule(),
        codex_agent_tasks_module=_AgentTasksModule(),
        cursor_path=Path("/tmp/codex-cursor.json"),
    )

    payload, cursor_state = pipeline.collect(
        developers=[
            DeveloperIdentity(
                developer_key="D1",
                name="dev",
                email="dev@example.com",
                machine_serial_id="SERIAL-1",
                claude_dirs=[],
                codex_dirs=["/home/dev/.codex"],
            )
        ],
        since=None,
        force=True,
        stored_cursors={},
        min_gap_seconds=3600,
    )

    assert cursor_state.selected_session_ids == {"PARENT1"}
    assert list(payload.agent_tasks) == ["PARENT1"]
