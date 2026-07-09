from __future__ import annotations

import logging
from datetime import datetime

from scrape_data.collectors import CollectorAdapter, CollectorRegistry, CursorStateStore
from scrape_data.collectors.models import CollectedPayload, DeveloperIdentity
from scrape_data.collectors.repos import CentralStoreRepository
from scrape_data.collectors.services.privacy import PrivacyService
from scrape_data.collectors.services.validation import ValidationService

logger = logging.getLogger(__name__)


class PushService:
    def __init__(
        self,
        *,
        discover_module,
        store_factory,
        registry: CollectorRegistry,
        privacy_service: PrivacyService | None = None,
        validation_service: ValidationService | None = None,
    ) -> None:
        self.discover = discover_module
        self.store_factory = store_factory
        self.registry = registry
        self.adapter = CollectorAdapter(registry)
        self.privacy = privacy_service or PrivacyService()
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
        store = CentralStoreRepository(self.store_factory(central_db))
        stats_before = store.stats()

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

        if not dry_run:
            store.upsert_developers(legacy_developers)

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
        payload = self.privacy.scrub(payload)
        raw = payload.to_raw()

        logger.info("[push] DB state before push:")
        for key, value in stats_before.items():
            if key != "backend":
                logger.info("         %s %6s rows", f"{key:<20}", value)

        if dry_run:
            store.close()
            return raw

        inserted = store.push(raw, force=force)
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

        store.close()
        return inserted
