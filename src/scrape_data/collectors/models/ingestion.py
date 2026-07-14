from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class DeveloperIdentity:
    developer_key: str
    name: str | None
    email: str | None
    machine_serial_hash: str | None = None
    claude_dirs: list[str] = field(default_factory=list)
    codex_dirs: list[str] = field(default_factory=list)

    @classmethod
    def from_legacy(cls, data: dict) -> "DeveloperIdentity":
        return cls(
            developer_key=data["developer_key"],
            name=data.get("name"),
            email=data.get("email"),
            machine_serial_hash=data.get("machine_serial_hash"),
            claude_dirs=list(data.get("claude_dirs") or []),
            codex_dirs=list(data.get("codex_dirs") or []),
        )

    def to_legacy(self) -> dict:
        return {
            "developer_key": self.developer_key,
            "name": self.name,
            "email": self.email,
            "machine_serial_hash": self.machine_serial_hash,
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


@dataclass(slots=True)
class EcosystemSelection:
    ecosystem: str
    payload: CollectedPayload
    cursor_state: CursorState
