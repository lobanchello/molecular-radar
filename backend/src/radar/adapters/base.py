from typing import Protocol

from .schemas import AdapterCapabilities, RawSourceRecord, SearchPage, SearchQuery


class SourceAdapter(Protocol):
    key: str
    version: str
    capabilities: AdapterCapabilities

    async def search(
        self, query: SearchQuery, cursor: str | None = None
    ) -> SearchPage: ...
    async def fetch(self, external_id: str) -> RawSourceRecord: ...
