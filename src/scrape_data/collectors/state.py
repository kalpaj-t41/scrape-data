"""
Persist per-session cursor state so pushes can run incrementally.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


class CursorStateStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._state = self._load()

    def _load(self) -> dict:
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text())
                if isinstance(data, dict) and isinstance(data.get("sessions"), dict):
                    return data
            except Exception:
                pass
        return {"sessions": {}}

    def session_cursors(self) -> dict[str, str | None]:
        sessions = self._state.get("sessions", {})
        return {
            sid: (entry.get("last_prompt_ts") if isinstance(entry, dict) else None)
            for sid, entry in sessions.items()
        }

    def update_many(self, session_ids: set[str], prompt_cursors: dict[str, str | None]) -> None:
        sessions = self._state.setdefault("sessions", {})
        now = datetime.now(tz=timezone.utc).isoformat()
        for session_id in session_ids:
            last_prompt_ts = prompt_cursors.get(session_id)
            if not session_id or not last_prompt_ts:
                continue
            sessions[session_id] = {
                "last_prompt_ts": last_prompt_ts,
                "updated_at": now,
            }

    def save(self) -> None:
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self._state, indent=2, sort_keys=True))
        tmp.replace(self.path)
