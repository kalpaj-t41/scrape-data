"""
Define the shared request and pipeline interface used by collector ecosystems.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from scrape_data.collectors.models import CollectedPayload, CursorState, DeveloperIdentity


@dataclass(slots=True)
class CollectionRequest:
    developers: list[DeveloperIdentity]
    since: datetime
    force: bool
    min_gap_seconds: float


class CollectorPipeline(Protocol):
    ecosystem: str

    def augment_developers(self, developers: list[DeveloperIdentity]) -> list[DeveloperIdentity]:
        ...

    def has_data(self) -> bool:
        ...

    def collect(
        self,
        developers: list[DeveloperIdentity],
        since: datetime,
        force: bool,
        stored_cursors: dict[str, str | None],
        min_gap_seconds: float,
    ) -> tuple[CollectedPayload, CursorState]:
        ...

    def cursor_path(self) -> Path:
        ...
