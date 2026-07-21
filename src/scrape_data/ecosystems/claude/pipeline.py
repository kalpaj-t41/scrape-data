"""
Coordinate Claude data collection into one ecosystem payload for push and compute.
"""

from __future__ import annotations

from pathlib import Path

from scrape_data.collectors.utils import filter_turn_events, select_sessions_for_push
from scrape_data.collectors.models import CollectedPayload, CursorState, DeveloperIdentity


class ClaudeCollectorPipeline:
    ecosystem = "claude"

    def __init__(
        self,
        *,
        session_index_module,
        session_meta_module,
        sessions_module,
        facets_module,
        app_state_module,
        plans_module,
        plugins_module,
        settings_module,
        agent_tasks_module,
        cursor_path: Path,
    ) -> None:
        self.session_index = session_index_module
        self.session_meta = session_meta_module
        self.sessions = sessions_module
        self.facets = facets_module
        self.app_state = app_state_module
        self.plans = plans_module
        self.plugins = plugins_module
        self.settings = settings_module
        self.agent_tasks = agent_tasks_module
        self._cursor_path = cursor_path

    def cursor_path(self) -> Path:
        return self._cursor_path

    def augment_developers(self, developers: list[DeveloperIdentity]) -> list[DeveloperIdentity]:
        return developers

    def has_data(self) -> bool:
        return True

    def collect(
        self,
        developers: list[DeveloperIdentity],
        since,
        force: bool,
        stored_cursors: dict[str, str | None],
        min_gap_seconds: float,
    ) -> tuple[CollectedPayload, CursorState]:
        legacy_developers = [dev.to_legacy() for dev in developers]
        current_cursors = self.session_index.collect_latest_prompts(legacy_developers, since=since)
        raw_session_metas = self.session_meta.collect(legacy_developers, since=since)
        jsonl_sessions = self.session_index.collect(legacy_developers, since=since)

        selected_session_ids = select_sessions_for_push(
            current_cursors,
            stored_cursors,
            force=force,
            min_gap_seconds=min_gap_seconds,
        )
        # New sessions must push immediately even if the prompt-cursor scan has not
        # produced a latest prompt timestamp yet for this stop-hook run.
        selected_session_ids.update(
            meta["session_id"]
            for meta in (*raw_session_metas, *jsonl_sessions)
            if meta.get("session_id") and meta["session_id"] not in stored_cursors
        )

        raw_session_metas = [
            meta for meta in raw_session_metas
            if meta["session_id"] in selected_session_ids
        ]
        jsonl_sessions = [
            meta for meta in jsonl_sessions
            if meta["session_id"] in selected_session_ids
        ]
        union_metas = self.session_index.merge_jsonl_primary(jsonl_sessions, raw_session_metas)
        for meta in union_metas:
            meta["last_prompt_ts"] = current_cursors.get(meta["session_id"])

        raw_turn_events = filter_turn_events(
            self.sessions.collect(legacy_developers, since=since),
            selected_session_ids,
            stored_cursors,
            force,
        )
        raw_busy_segments = [
            seg for seg in self.sessions.collect_segments(legacy_developers, since=since)
            if seg["session_id"] in selected_session_ids
        ]
        raw_facets = {
            sid: data for sid, data in self.facets.collect(legacy_developers).items()
            if sid in selected_session_ids
        }
        raw_app_state = self.app_state.collect(legacy_developers)
        raw_plans = self.plans.collect(legacy_developers)
        raw_agent_tasks = {
            sid: data for sid, data in self.agent_tasks.collect(legacy_developers, since=since).items()
            if sid in selected_session_ids
        }
        self.plugins.collect(legacy_developers)
        self.settings.collect(legacy_developers)

        payload = CollectedPayload(
            session_metas=union_metas,
            turn_events=raw_turn_events,
            busy_segments=raw_busy_segments,
            facets=raw_facets,
            app_state=raw_app_state,
            plans=raw_plans,
            agent_tasks=raw_agent_tasks,
        )
        cursor_state = CursorState(
            ecosystem=self.ecosystem,
            stored_cursors=stored_cursors,
            current_cursors=current_cursors,
            selected_session_ids=selected_session_ids,
        )
        return payload, cursor_state
