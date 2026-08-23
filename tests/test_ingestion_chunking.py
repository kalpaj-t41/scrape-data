import json
from datetime import datetime, timezone

import pytest

from scrape_data.collectors.models.ingestion import CollectedPayload


def _payload(*, session_id: str, size: int) -> dict:
    return {
        "session_id": session_id,
        "developer_key": "dev-1",
        "text": "x" * size,
    }


def test_chunk_by_size_keeps_sessions_together():
    payload = CollectedPayload(
        session_metas=[{"session_id": "s1"}, {"session_id": "s2"}],
        turn_events=[_payload(session_id="s1", size=100), _payload(session_id="s2", size=100)],
        busy_segments=[_payload(session_id="s1", size=100), _payload(session_id="s2", size=100)],
        facets={"s1": {"outcome": "ok"}, "s2": {"outcome": "ok"}},
        app_state={"dev-1": {"total_startups": 1}},
        plans={"dev-1": {"total_plans": 1}},
    )

    chunks = payload.chunk_by_size(max_bytes=600)

    assert len(chunks) == 2
    assert [m["session_id"] for m in chunks[0]["session_metas"]] == ["s1"]
    assert [m["session_id"] for m in chunks[1]["session_metas"]] == ["s2"]
    assert all(len(json.dumps(chunk, separators=(",", ":")).encode()) <= 600 for chunk in chunks)


def test_chunk_by_size_rejects_unsplittable_single_record():
    payload = CollectedPayload(
        session_metas=[{"session_id": "s1"}],
        turn_events=[_payload(session_id="s1", size=1000)],
    )

    with pytest.raises(ValueError, match="single session record"):
        payload.chunk_by_size(max_bytes=100)


def test_chunk_by_size_serializes_datetime_records():
    payload = CollectedPayload(
        session_metas=[{"session_id": "s1"}],
        turn_events=[
            {
                "session_id": "s1",
                "event_ts": datetime(2026, 8, 23, tzinfo=timezone.utc),
            }
        ],
    )

    chunks = payload.chunk_by_size(max_bytes=1_000)

    assert len(chunks) == 1
    assert chunks[0]["turn_events"][0]["event_ts"] == datetime(
        2026, 8, 23, tzinfo=timezone.utc
    )
