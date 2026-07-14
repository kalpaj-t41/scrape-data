"""
Store and return the set of collector pipelines available for a run.
"""

from __future__ import annotations

from scrape_data.collectors.base import CollectorPipeline


class CollectorRegistry:
    def __init__(self) -> None:
        self._pipelines: dict[str, CollectorPipeline] = {}

    def register(self, pipeline: CollectorPipeline) -> None:
        self._pipelines[pipeline.ecosystem] = pipeline

    def all(self) -> list[CollectorPipeline]:
        return [self._pipelines[key] for key in sorted(self._pipelines)]

