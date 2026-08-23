from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from scrape_data.collectors.models.ingestion import CollectedPayload, CursorState
from scrape_data.collectors.services.push import PushService


class _FakeDiscover:
    @staticmethod
    def build_developer_map():
        return [
            {
                "developer_key": "D1",
                "name": "dev",
                "email": "dev@example.com",
                "machine_serial_id": "SERIAL-1",
                "claude_dirs": ["/home/dev/.claude"],
                "codex_dirs": [],
            }
        ]


class _FakeOutboxStore:
    def __init__(self) -> None:
        self.build_calls = 0

    def build_envelope(self, *, developers, payload, force):
        self.build_calls += 1
        raise AssertionError("build_envelope should not be called when no sessions crossed the gap")

    def save_pending(self, envelope) -> None:
        raise AssertionError("save_pending should not be called when no sessions crossed the gap")

    def pending(self):
        return []

    def mark_sent(self, envelope) -> None:
        raise AssertionError("mark_sent should not be called when no sessions crossed the gap")


class _FakeIngestionClient:
    def __init__(self) -> None:
        self.send_calls = 0

    def send(self, envelope):
        self.send_calls += 1
        raise AssertionError("send should not be called when no sessions crossed the gap")


class _FakeValidationService:
    def validate(self, payload) -> None:
        return None


class _FakePipeline:
    ecosystem = "claude"

    def cursor_path(self):
        return Path("/tmp/push-service-test-cursor.json")

    def has_data(self) -> bool:
        return True

    def augment_developers(self, developers):
        return developers

    def collect(self, developers, since, force, stored_cursors, min_gap_seconds):
        return (
            CollectedPayload(
                app_state={"D1": {"developer_key": "D1", "total_startups": 1}},
                plans={"D1": {"developer_key": "D1", "total_plans": 1}},
            ),
            CursorState(
                ecosystem=self.ecosystem,
                stored_cursors={"S1": "2026-07-21T09:00:00+00:00"},
                current_cursors={"S1": "2026-07-21T09:10:00+00:00"},
                selected_session_ids=set(),
            ),
        )


class _FakeRegistry:
    def all(self):
        return [_FakePipeline()]


def test_push_service_skips_ingestion_when_no_sessions_cross_gap():
    outbox_store = _FakeOutboxStore()
    ingestion_client = _FakeIngestionClient()
    service = PushService(
        discover_module=_FakeDiscover(),
        outbox_store=outbox_store,
        ingestion_client=ingestion_client,
        registry=_FakeRegistry(),
        validation_service=_FakeValidationService(),
    )

    result = service.run(
        central_db=None,
        since=datetime(2026, 7, 21, tzinfo=timezone.utc),
        dry_run=False,
        force=False,
        min_gap_seconds=1800,
    )

    assert result == {"skipped": True, "reason": "min_prompt_gap"}
    assert outbox_store.build_calls == 0
    assert ingestion_client.send_calls == 0
