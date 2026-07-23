from __future__ import annotations

from scrape_data.collectors.models import CollectedPayload


class ValidationService:
    def validate(self, payload: CollectedPayload) -> None:
        session_ids = set()
        for meta in payload.session_metas:
            session_id = meta.get("session_id")
            if not session_id:
                raise ValueError("session_meta missing session_id")
            session_ids.add(session_id)

        for session_id, task_data in payload.agent_tasks.items():
            task_session_id = task_data.get("session_id") or session_id
            if task_session_id not in session_ids:
                raise ValueError(
                    f"agent_tasks references unknown session_id={task_session_id}"
                )
