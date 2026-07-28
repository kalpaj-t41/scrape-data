"""
Coordinate Codex session collection into one ecosystem payload for push and compute.
"""

from __future__ import annotations

from pathlib import Path

from scrape_data.collectors.utils import filter_turn_events, select_sessions_for_push
from scrape_data.collectors.models import CollectedPayload, CursorState, DeveloperIdentity


class CodexCollectorPipeline:
    ecosystem = "codex"

    def __init__(
        self,
        *,
        codex_sessions_module,
        codex_agent_tasks_module,
        cursor_path: Path,
    ) -> None:
        self.codex_sessions = codex_sessions_module
        self.codex_agent_tasks = codex_agent_tasks_module
        self._cursor_path = cursor_path

    def cursor_path(self) -> Path:
        return self._cursor_path

    def augment_developers(self, developers: list[DeveloperIdentity]) -> list[DeveloperIdentity]:
        legacy = [dev.to_legacy() for dev in developers]
        augmented = self.codex_sessions.augment_developer_map(legacy)
        return [DeveloperIdentity.from_legacy(dev) for dev in augmented]

    def has_data(self) -> bool:
        return bool(self.codex_sessions.find_codex_dirs())

    def collect(
        self,
        developers: list[DeveloperIdentity],
        since,
        force: bool,
        stored_cursors: dict[str, str | None],
        min_gap_seconds: float,
    ) -> tuple[CollectedPayload, CursorState]:
        legacy_developers = [dev.to_legacy() for dev in developers]
        raw = self.codex_sessions.collect(legacy_developers, since=since)
        raw_agent_tasks = self.codex_agent_tasks.collect(legacy_developers, since=since)
        current_cursors = {
            meta["session_id"]: meta.get("last_prompt_ts")
            for meta in raw["session_metas"]
            if meta.get("session_id")
        }
        selected_session_ids = select_sessions_for_push(
            current_cursors,
            stored_cursors,
            force=force,
            min_gap_seconds=min_gap_seconds,
        )
        metas = [
            meta for meta in raw["session_metas"]
            if meta["session_id"] in selected_session_ids
        ]
        for meta in metas:
            meta["last_prompt_ts"] = current_cursors.get(meta["session_id"])
        payload = CollectedPayload(
            session_metas=metas,
            turn_events=filter_turn_events(
                raw["turn_events"],
                selected_session_ids,
                stored_cursors,
                force,
            ),
            busy_segments=[
                seg for seg in raw["busy_segments"]
                if seg["session_id"] in selected_session_ids
            ],
            agent_tasks={
                sid: data for sid, data in raw_agent_tasks.items()
                if sid in selected_session_ids
            },
        )
        cursor_state = CursorState(
            ecosystem=self.ecosystem,
            stored_cursors=stored_cursors,
            current_cursors=current_cursors,
            selected_session_ids=selected_session_ids,
        )
        return payload, cursor_state
