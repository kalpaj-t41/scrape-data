from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

from scrape_data.collectors.machine_identity import get_machine_identity

OUTBOX_ROOT_ENV = "SCRAPE_DATA_OUTBOX_DIR"
DEFAULT_OUTBOX_ROOT = Path.home() / ".claude-metrics-prod" / "outbox"


@dataclass(slots=True)
class OutboxEnvelope:
    request_id: str
    idempotency_key: str
    path: Path
    body: dict
    created_at: str
    batch_id: str | None = None
    chunk_index: int | None = None
    chunk_count: int | None = None
    batch_session_ids: list[str] | None = None


class OutboxStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or _outbox_root()
        self.pending_dir = self.root / "pending"
        self.sent_dir = self.root / "sent"
        self.failed_dir = self.root / "failed"
        self.pending_dir.mkdir(parents=True, exist_ok=True)
        self.sent_dir.mkdir(parents=True, exist_ok=True)
        self.failed_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        os.chmod(self.pending_dir, 0o700)
        os.chmod(self.sent_dir, 0o700)
        os.chmod(self.failed_dir, 0o700)

    def build_envelope(self, *, developers: list[dict], payload: dict, force: bool, batch_id: str | None = None, chunk_index: int | None = None, chunk_count: int | None = None, batch_session_ids: list[str] | None = None) -> OutboxEnvelope:
        created_at = _utcnow().isoformat()
        request_id = str(uuid4())
        machine_identity = get_machine_identity(allow_create=True) or {}
        body = {
            "client_version": _client_version(),
            "machine_serial_id": _machine_serial_id(developers, machine_identity),
            "sent_at": created_at,
            "force": force,
            "developers": developers,
            "payload": payload,
        }
        if batch_id is not None:
            body.update({
                "batch_id": batch_id,
                "chunk_id": request_id,
                "chunk_index": chunk_index,
                "chunk_count": chunk_count,
                "batch_session_ids": batch_session_ids or [],
            })
        idempotency_key = uuid4().hex
        filename = f"{created_at.replace(':', '').replace('-', '')}-{request_id}.json"
        return OutboxEnvelope(
            request_id=request_id,
            idempotency_key=idempotency_key,
            path=self.pending_dir / filename,
            body=body,
            created_at=created_at,
            batch_id=batch_id,
            chunk_index=chunk_index,
            chunk_count=chunk_count,
            batch_session_ids=batch_session_ids,
        )

    def save_pending(self, envelope: OutboxEnvelope) -> None:
        tmp_path = envelope.path.with_suffix(".tmp")
        tmp_path.write_text(_json_dumps({
            "request_id": envelope.request_id,
            "idempotency_key": envelope.idempotency_key,
            "created_at": envelope.created_at,
            "body": envelope.body,
        }))
        os.chmod(tmp_path, 0o600)
        tmp_path.replace(envelope.path)
        os.chmod(envelope.path, 0o600)

    def pending(self) -> list[OutboxEnvelope]:
        envelopes: list[OutboxEnvelope] = []
        for path in sorted(self.pending_dir.glob("*.json")):
            data = json.loads(path.read_text())
            envelopes.append(
                OutboxEnvelope(
                    request_id=data["request_id"],
                    idempotency_key=data["idempotency_key"],
                    created_at=data["created_at"],
                    path=path,
                    body=data["body"],
                    batch_id=data["body"].get("batch_id"),
                    chunk_index=data["body"].get("chunk_index"),
                    chunk_count=data["body"].get("chunk_count"),
                    batch_session_ids=data["body"].get("batch_session_ids"),
                )
            )
        return envelopes

    def mark_sent(self, envelope: OutboxEnvelope) -> None:
        destination = self.sent_dir / envelope.path.name
        envelope.path.replace(destination)
        os.chmod(destination, 0o600)
        envelope.path = destination

    def quarantine(self, envelope: OutboxEnvelope) -> None:
        destination = self.failed_dir / envelope.path.name
        envelope.path.replace(destination)
        os.chmod(destination, 0o600)
        envelope.path = destination


def _machine_serial_id(developers: list[dict], machine_identity: dict) -> str | None:
    for developer in developers:
        serial = developer.get("machine_serial_id")
        if serial:
            return serial
    serial = machine_identity.get("serial")
    return serial if isinstance(serial, str) and serial else None


def _client_version() -> str:
    try:
        from importlib.metadata import version

        return version("scrape-data")
    except Exception:
        return "unknown"


def _outbox_root() -> Path:
    raw = os.environ.get(OUTBOX_ROOT_ENV)
    return Path(raw).expanduser() if raw else DEFAULT_OUTBOX_ROOT


def _json_dumps(data: dict) -> str:
    return json.dumps(data, sort_keys=True, indent=2, default=_json_default)


def _json_default(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    raise TypeError(f"Object of type {value.__class__.__name__} is not JSON serializable")


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)
