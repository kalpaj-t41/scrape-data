from __future__ import annotations

from datetime import datetime

from scrape_data.collectors.repos import CentralStoreRepository


class ComputeService:
    def __init__(self, *, store_factory) -> None:
        self.store_factory = store_factory

    def load_raw(self, *, central_db, since: datetime) -> tuple[dict, dict[str, str]]:
        store = CentralStoreRepository(self.store_factory(central_db))
        raw = store.pull_raw(since=since)
        dev_name_map = store.developer_names()
        store.close()
        return raw, dev_name_map
