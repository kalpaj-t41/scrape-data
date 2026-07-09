from __future__ import annotations

from datetime import datetime
from typing import Protocol


class RawStoreRepository(Protocol):
    def stats(self) -> dict:
        ...

    def upsert_developers(self, developer_map: list[dict]) -> int:
        ...

    def push(self, raw: dict, force: bool = False) -> dict:
        ...

    def pull_raw(self, since: datetime | None = None) -> dict:
        ...

    def developer_names(self) -> dict[str, str]:
        ...

    def close(self) -> None:
        ...


class CentralStoreRepository:
    def __init__(self, store) -> None:
        self.store = store

    def stats(self) -> dict:
        return self.store.stats()

    def upsert_developers(self, developer_map: list[dict]) -> int:
        return self.store.upsert_developers(developer_map)

    def push(self, raw: dict, force: bool = False) -> dict:
        return self.store.push(raw, force=force)

    def pull_raw(self, since: datetime | None = None) -> dict:
        return self.store.pull_raw(since=since)

    def developer_names(self) -> dict[str, str]:
        return self.store.developer_names()

    def close(self) -> None:
        self.store.close()
