from __future__ import annotations

from scrape_data.collectors.models import CollectedPayload


class PrivacyService:
    def scrub(self, payload: CollectedPayload) -> CollectedPayload:
        return payload

