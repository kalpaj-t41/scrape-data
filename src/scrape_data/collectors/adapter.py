"""
Run all registered collector pipelines behind one adapter interface.
"""

from __future__ import annotations

from scrape_data.collectors.registry import CollectorRegistry
from scrape_data.collectors.models import DeveloperIdentity, EcosystemSelection


class CollectorAdapter:
    def __init__(self, registry: CollectorRegistry) -> None:
        self.registry = registry

    def augment_developers(self, developers: list[DeveloperIdentity]) -> list[DeveloperIdentity]:
        current = developers
        for pipeline in self.registry.all():
            current = pipeline.augment_developers(current)
        return current

    def collect_all(
        self,
        developers: list[DeveloperIdentity],
        since,
        force: bool,
        min_gap_seconds: float,
        cursor_states: dict[str, dict[str, str | None]],
    ) -> list[EcosystemSelection]:
        selections: list[EcosystemSelection] = []
        for pipeline in self.registry.all():
            if not pipeline.has_data():
                continue
            payload, cursor_state = pipeline.collect(
                developers=developers,
                since=since,
                force=force,
                stored_cursors=cursor_states.get(pipeline.ecosystem, {}),
                min_gap_seconds=min_gap_seconds,
            )
            selections.append(
                EcosystemSelection(
                    ecosystem=pipeline.ecosystem,
                    payload=payload,
                    cursor_state=cursor_state,
                )
            )
        return selections
