from __future__ import annotations

import logging
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from uuid import uuid4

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

        chunk_limit = int(os.environ.get("SCRAPE_DATA_CHUNK_BYTES", str(3 * 1024 * 1024)))
        chunks = payload.chunk_by_size(max_bytes=chunk_limit)
        batch_id = str(uuid4()) if len(chunks) > 1 else None
        session_ids = sorted(payload.session_ids())
        current_envelopes = []
        for index, chunk in enumerate(chunks):
            envelope = self.outbox_store.build_envelope(
                developers=legacy_developers,
                payload=chunk,
                force=force,
                batch_id=batch_id,
                chunk_index=index if batch_id else None,
                chunk_count=len(chunks) if batch_id else None,
                batch_session_ids=session_ids if batch_id else None,
            )
            self.outbox_store.save_pending(envelope)
            current_envelopes.append(envelope)
        current_request_ids = {envelope.request_id for envelope in current_envelopes}
        acknowledged_current: set[str] = set()
        inserted: dict[str, int] | None = None
        pending = self._rechunk_legacy_pending(self.outbox_store.pending(), chunk_limit=chunk_limit)
        parallel = int(os.environ.get("SCRAPE_DATA_INGEST_CONCURRENCY", "3"))
        parallel = max(1, min(parallel, 8))
        groups: dict[str, list] = {}
        for envelope in pending:
            groups.setdefault(envelope.batch_id or envelope.request_id, []).append(envelope)
        for group in groups.values():
            with ThreadPoolExecutor(max_workers=parallel) as pool:
                futures = {pool.submit(self.ingestion_client.send, envelope): envelope for envelope in group}
                for future in as_completed(futures):
                    envelope = futures[future]
                    response = future.result()
                    if not getattr(response, "chunk_complete", True):
                        raise RuntimeError("ingestion API did not confirm chunk completion")
                    self.outbox_store.mark_sent(envelope)
                    if envelope.request_id in current_request_ids:
                        acknowledged_current.add(envelope.request_id)
                        inserted = _merge_inserted(inserted, response.inserted)

        if inserted is None or acknowledged_current != current_request_ids:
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

    def _rechunk_legacy_pending(self, pending, *, chunk_limit: int):
        result = []
        for envelope in pending:
            if envelope.body.get("batch_id"):
                result.append(envelope)
                continue
            payload = envelope.body.get("payload") or {}
            candidate = CollectedPayload(
                session_metas=list(payload.get("session_metas") or []),
                turn_events=list(payload.get("turn_events") or []),
                busy_segments=list(payload.get("busy_segments") or []),
                facets=dict(payload.get("facets") or {}),
                app_state=dict(payload.get("app_state") or {}),
                plans=dict(payload.get("plans") or {}),
                agent_tasks=dict(payload.get("agent_tasks") or {}),
            )
            if len(json.dumps(envelope.body, sort_keys=True, separators=(",", ":")).encode("utf-8")) <= chunk_limit:
                result.append(envelope)
                continue
            chunks = candidate.chunk_by_size(max_bytes=chunk_limit)
            batch_id = str(uuid4())
            session_ids = sorted(candidate.session_ids())
            for index, chunk in enumerate(chunks):
                replacement = self.outbox_store.build_envelope(
                    developers=list(envelope.body.get("developers") or []),
                    payload=chunk,
                    force=bool(envelope.body.get("force", False)),
                    batch_id=batch_id,
                    chunk_index=index,
                    chunk_count=len(chunks),
                    batch_session_ids=session_ids,
                )
                self.outbox_store.save_pending(replacement)
                result.append(replacement)
            self.outbox_store.quarantine(envelope)
        return result


def _merge_inserted(current: dict[str, int] | None, addition: dict[str, int]) -> dict[str, int]:
    result = dict(current or {})
    for key, value in addition.items():
        result[key] = result.get(key, 0) + value
    return result
