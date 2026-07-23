from __future__ import annotations

import pytest

from scrape_data.collectors.models.ingestion import CollectedPayload
from scrape_data.collectors.services.validation import ValidationService


def test_validation_rejects_agent_tasks_without_session_meta():
    payload = CollectedPayload(
        session_metas=[{"session_id": "S1"}],
        agent_tasks={
            "S2": {
                "session_id": "S2",
                "developer_key": "D1",
                "tasks": [],
                "background_tasks": [],
            }
        },
    )

    with pytest.raises(ValueError, match=r"agent_tasks references unknown session_id=S2"):
        ValidationService().validate(payload)
