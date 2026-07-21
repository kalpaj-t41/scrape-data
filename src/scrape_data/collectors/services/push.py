from __future__ import annotations

import logging
from datetime import datetime

from scrape_data.collectors import CollectorAdapter, CollectorRegistry, CursorStateStore
from scrape_data.collectors.models import CollectedPayload, DeveloperIdentity
from scrape_data.collectors.services.validation import ValidationService

logger = logging.getLogger(__name__)


class PushService:
    def __init__(
        self,
        *,
        discover_module,
        outbox_store,
        ingestion_client,
        registry: CollectorRegistry,
        validation_service: ValidationService | None = None,
    ) -> None:
        self.discover = discover_module
        self.outbox_store = outbox_store
        self.ingestion_client = ingestion_client
        self.registry = registry
        self.adapter = CollectorAdapter(registry)
        self.validation = validation_service or ValidationService()

    def run(
        self,
        *,
        central_db,
        since: datetime,
        dry_run: bool,
        force: bool,
        min_gap_seconds: float,
    ) -> dict | None:
        developers = [
            DeveloperIdentity.from_legacy(dev)
            for dev in self.discover.build_developer_map()
        ]
        developers = self.adapter.augment_developers(developers)
        legacy_developers = [dev.to_legacy() for dev in developers]

        cursor_stores = {
            pipeline.ecosystem: CursorStateStore(pipeline.cursor_path())
            for pipeline in self.registry.all()
        }
        cursor_states = {
            ecosystem: cursor_store.session_cursors()
            for ecosystem, cursor_store in cursor_stores.items()
        }

        selections = self.adapter.collect_all(
            developers=developers,
            since=since,
            force=force,
            min_gap_seconds=min_gap_seconds,
            cursor_states=cursor_states,
        )

        payload = CollectedPayload()
        for selection in selections:
            payload.extend(selection.payload)

        self.validation.validate(payload)
        raw = payload.to_raw()

        if dry_run:
            return raw

        if not any(selection.cursor_state.selected_session_ids for selection in selections):
            logger.info("[push] No sessions crossed min prompt gap; skipping ingestion API call")
            return {
                "skipped": True,
                "reason": "min_prompt_gap",
            }

        current_envelope = self.outbox_store.build_envelope(
            developers=legacy_developers,
            payload=raw,
            force=force,
        )
        self.outbox_store.save_pending(current_envelope)
        inserted: dict[str, int] | None = None
        for envelope in self.outbox_store.pending():
            response = self.ingestion_client.send(envelope)
            if not response.cursor_safe:
                raise RuntimeError("ingestion API did not confirm cursor safety")
            self.outbox_store.mark_sent(envelope)
            if envelope.request_id == current_envelope.request_id:
                inserted = response.inserted

        if inserted is None:
            raise RuntimeError("current payload was not confirmed by the ingestion API")

        for selection in selections:
            cursor_store = cursor_stores[selection.ecosystem]
            cursor_store.update_many(
                selection.cursor_state.selected_session_ids,
                selection.cursor_state.current_cursors,
            )
            cursor_store.save()

        logger.info("[push] Rows inserted this run:")
        for key, value in inserted.items():
            logger.info("         %s %6s rows", f"{key:<20}", value)

        return inserted
