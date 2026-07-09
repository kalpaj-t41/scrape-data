from __future__ import annotations

from scrape_data.collectors.models import CollectedPayload


class ValidationService:
    def validate(self, payload: CollectedPayload) -> None:
        for meta in payload.session_metas:
            if not meta.get("session_id"):
                raise ValueError("session_meta missing session_id")
