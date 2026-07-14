"""
Provide shared helpers for incremental session selection and turn-event filtering.
"""

from __future__ import annotations

from datetime import datetime


def parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def select_sessions_for_push(
    current_prompt_cursors: dict[str, str | None],
    stored_prompt_cursors: dict[str, str | None],
    force: bool,
    min_gap_seconds: float,
) -> set[str]:
    if force:
        return set(current_prompt_cursors)

    selected: set[str] = set()
    for session_id, current_prompt_ts in current_prompt_cursors.items():
        stored_prompt_ts = stored_prompt_cursors.get(session_id)
        if current_prompt_ts is None:
            if session_id not in stored_prompt_cursors:
                selected.add(session_id)
            continue
        current_dt = parse_iso(current_prompt_ts)
        stored_dt = parse_iso(stored_prompt_ts)
        if stored_dt is None:
            selected.add(session_id)
            continue
        if not current_dt or current_dt <= stored_dt:
            continue
        if (current_dt - stored_dt).total_seconds() >= min_gap_seconds:
            selected.add(session_id)
    return selected


def filter_turn_events(
    events: list[dict],
    selected_session_ids: set[str],
    stored_prompt_cursors: dict[str, str | None],
    force: bool,
) -> list[dict]:
    filtered: list[dict] = []
    for event in events:
        session_id = event.get("session_id")
        if session_id not in selected_session_ids:
            continue
        if force:
            filtered.append(event)
            continue

        cursor_dt = parse_iso(stored_prompt_cursors.get(session_id))
        if cursor_dt is None:
            filtered.append(event)
            continue

        if event.get("event_type") == "skill":
            skill_dt = parse_iso(event.get("ts"))
            if skill_dt and skill_dt > cursor_dt:
                filtered.append(event)
            continue

        user_dt = parse_iso(event.get("user_ts"))
        if user_dt and user_dt > cursor_dt:
            filtered.append(event)
    return filtered
