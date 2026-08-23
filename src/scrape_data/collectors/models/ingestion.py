from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
import json
from typing import Any


@dataclass(slots=True)
class DeveloperIdentity:
    developer_key: str
    name: str | None
    email: str | None
    machine_serial_id: str | None = None
    claude_dirs: list[str] = field(default_factory=list)
    codex_dirs: list[str] = field(default_factory=list)

    @classmethod
    def from_legacy(cls, data: dict) -> "DeveloperIdentity":
        return cls(
            developer_key=data["developer_key"],
            name=data.get("name"),
            email=data.get("email"),
            machine_serial_id=data.get("machine_serial_id"),
            claude_dirs=list(data.get("claude_dirs") or []),
            codex_dirs=list(data.get("codex_dirs") or []),
        )

    def to_legacy(self) -> dict:
        return {
            "developer_key": self.developer_key,
            "name": self.name,
            "email": self.email,
            "machine_serial_id": self.machine_serial_id,
            "claude_dirs": list(self.claude_dirs),
            "codex_dirs": list(self.codex_dirs),
        }


@dataclass(slots=True)
class CursorState:
    ecosystem: str
    stored_cursors: dict[str, str | None]
    current_cursors: dict[str, str | None]
    selected_session_ids: set[str] = field(default_factory=set)


@dataclass(slots=True)
class CollectedPayload:
    session_metas: list[dict] = field(default_factory=list)
    turn_events: list[dict] = field(default_factory=list)
    busy_segments: list[dict] = field(default_factory=list)
    facets: dict[str, dict] = field(default_factory=dict)
    app_state: dict[str, dict] = field(default_factory=dict)
    plans: dict[str, dict] = field(default_factory=dict)
    agent_tasks: dict[str, dict] = field(default_factory=dict)

    def to_raw(self) -> dict:
        return {
            "session_metas": list(self.session_metas),
            "turn_events": list(self.turn_events),
            "busy_segments": list(self.busy_segments),
            "facets": dict(self.facets),
            "app_state": dict(self.app_state),
            "plans": dict(self.plans),
            "agent_tasks": dict(self.agent_tasks),
        }

    def extend(self, other: "CollectedPayload") -> None:
        self.session_metas.extend(other.session_metas)
        self.turn_events.extend(other.turn_events)
        self.busy_segments.extend(other.busy_segments)
        self.facets.update(other.facets)
        self.app_state.update(other.app_state)
        self.plans.update(other.plans)
        self.agent_tasks.update(other.agent_tasks)

    def session_ids(self) -> set[str]:
        ids = {item.get("session_id") for item in self.session_metas}
        ids.update(item.get("session_id") for item in self.turn_events)
        ids.update(item.get("session_id") for item in self.busy_segments)
        ids.update(self.facets.keys())
        ids.update(self.agent_tasks.keys())
        return {value for value in ids if isinstance(value, str) and value}

    def chunk_by_size(self, *, max_bytes: int) -> list[dict[str, Any]]:
        """Partition payload into session-safe, compact-JSON-sized chunks."""
        sessions = sorted(self.session_ids())
        if not sessions:
            return [self.to_raw()]
        shared = {
            "app_state": dict(self.app_state),
            "plans": dict(self.plans),
        }
        by_session: dict[str, CollectedPayload] = {}
        for sid in sessions:
            chunk = CollectedPayload(
                session_metas=[m for m in self.session_metas if m.get("session_id") == sid],
                turn_events=[m for m in self.turn_events if m.get("session_id") == sid],
                busy_segments=[m for m in self.busy_segments if m.get("session_id") == sid],
                facets={sid: self.facets[sid]} if sid in self.facets else {},
                agent_tasks={sid: self.agent_tasks[sid]} if sid in self.agent_tasks else {},
            )
            by_session[sid] = chunk
        chunks: list[dict[str, Any]] = []
        current = CollectedPayload(**shared)
        for sid in sessions:
            candidate = _merge_payloads(current, by_session[sid])
            if _payload_size(candidate.to_raw()) <= max_bytes:
                current = candidate
                continue
            if not current.session_ids():
                chunks.extend(_split_single_session(_merge_payloads(current, by_session[sid]), max_bytes=max_bytes))
                current = CollectedPayload(**shared)
                continue
            chunks.append(current.to_raw())
            current = CollectedPayload(**shared)
            if _payload_size(_merge_payloads(current, by_session[sid]).to_raw()) <= max_bytes:
                current = _merge_payloads(current, by_session[sid])
            else:
                chunks.extend(_split_single_session(by_session[sid], max_bytes=max_bytes))
        if current.session_ids() or not chunks:
            if _payload_size(current.to_raw()) <= max_bytes:
                chunks.append(current.to_raw())
            else:
                chunks.extend(_split_single_session(current, max_bytes=max_bytes))
        return chunks


def _merge_payloads(left: CollectedPayload, right: CollectedPayload) -> CollectedPayload:
    result = CollectedPayload(
        session_metas=list(left.session_metas),
        turn_events=list(left.turn_events),
        busy_segments=list(left.busy_segments),
        facets=dict(left.facets),
        app_state=dict(left.app_state),
        plans=dict(left.plans),
        agent_tasks=dict(left.agent_tasks),
    )
    result.extend(right)
    return result


def _payload_size(raw: dict[str, Any]) -> int:
    return len(
        json.dumps(
            raw,
            sort_keys=True,
            separators=(",", ":"),
            default=_json_default,
        ).encode("utf-8")
    )


def _json_default(value: Any) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    raise TypeError(f"Object of type {value.__class__.__name__} is not JSON serializable")


def _split_single_session(payload: CollectedPayload, *, max_bytes: int) -> list[dict[str, Any]]:
    records = [("turn_events", record) for record in payload.turn_events]
    records.extend(("busy_segments", record) for record in payload.busy_segments)
    if not records:
        raise ValueError("one session exceeds the chunk limit without splittable records")
    chunks: list[dict[str, Any]] = []
    current = CollectedPayload(
        session_metas=list(payload.session_metas),
        facets=dict(payload.facets),
        app_state=dict(payload.app_state),
        plans=dict(payload.plans),
        agent_tasks=dict(payload.agent_tasks),
    )
    for kind, record in records:
        trial = _merge_payloads(current, CollectedPayload(
            turn_events=[record] if kind == "turn_events" else [],
            busy_segments=[record] if kind == "busy_segments" else [],
        ))
        if _payload_size(trial.to_raw()) > max_bytes:
            if not current.turn_events and not current.busy_segments:
                raise ValueError("a single session record exceeds the chunk limit")
            chunks.append(current.to_raw())
            current = CollectedPayload()
            current = _merge_payloads(current, CollectedPayload(
                session_metas=list(payload.session_metas) if not chunks else [],
                facets=dict(payload.facets) if not chunks else {},
                app_state=dict(payload.app_state) if not chunks else {},
                plans=dict(payload.plans) if not chunks else {},
                agent_tasks=dict(payload.agent_tasks) if not chunks else {},
                turn_events=[record] if kind == "turn_events" else [],
                busy_segments=[record] if kind == "busy_segments" else [],
            ))
        else:
            current = trial
    if current.turn_events or current.busy_segments or not chunks:
        chunks.append(current.to_raw())
    return chunks


@dataclass(slots=True)
class EcosystemSelection:
    ecosystem: str
    payload: CollectedPayload
    cursor_state: CursorState
