"""Bounded collection; persistence is injected, not owned by adapters."""

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from typing import Protocol
from uuid import UUID

from radar.adapters.schemas import RawSourceRecord, SearchQuery
from radar.core.exceptions.tasks import PermanentError, RateLimitError, TemporaryError


@dataclass(frozen=True)
class StoredPage:
    record_ids: tuple[UUID, ...]
    eligible_ids: tuple[UUID, ...]


class StorePage(Protocol):
    async def __call__(self, records: tuple[RawSourceRecord, ...]) -> StoredPage: ...


@dataclass
class Collection:
    record_ids: set[UUID] = field(default_factory=set)
    eligible_ids: set[UUID] = field(default_factory=set)
    seen_external_ids: set[str] = field(default_factory=set)
    total: int | None = None
    pages: int = 0
    complete: bool = True
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    retry_after: float | None = None
    temporary: bool = False

    def query_log(self, query):
        if self.complete:
            status = "found" if self.seen_external_ids else "no_matches"
            count = len(self.seen_external_ids)
        elif self.seen_external_ids:
            status, count = "found", len(self.seen_external_ids)
        else:
            status, count = "unavailable", None
        return {
            "query": query.expression,
            "status": status,
            "records_count": count,
            "checked_at": datetime.now(UTC).isoformat(),
            "error": self.error or ("INCOMPLETE" if not self.complete else None),
        }


def observed_at(record, as_of):
    """Never infer historic availability from an old publication date alone."""
    cutoff = datetime.combine(as_of, time.max, tzinfo=UTC)
    return record.fetched_at <= cutoff and all(
        value is None or value <= cutoff
        for value in (record.published_at, record.updated_at)
    )


async def collect_query(
    adapter, query: SearchQuery, store: StorePage, *, max_pages=100, deadline=None
):
    if adapter.key != query.source_key or not adapter.capabilities.search:
        raise ValueError("Adapter/query mismatch")
    out = Collection()
    cursor = None
    seen_cursors = set()
    remaining = query.limit
    for _ in range(max_pages):
        try:
            if deadline is not None and asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError
            # Bound the external request, rather than cancelling persistence of
            # pages that were already fetched and validated.
            async with asyncio.timeout_at(deadline):
                page = await adapter.search(query, cursor)
        except TimeoutError:
            out.complete = False
            out.error = "COLLECTION_TIME_BUDGET"
            out.warnings.append("Source collection reached its time budget")
            break
        except (TemporaryError, PermanentError) as exc:
            out.complete = False
            out.error = type(exc).__name__
            out.temporary = isinstance(exc, TemporaryError)
            if isinstance(exc, RateLimitError):
                out.retry_after = exc.retry_after
            break
        if page.total is not None:
            if out.total is not None and out.total != page.total:
                out.complete = False
                out.warnings.append("Search total changed during pagination")
            out.total = page.total
        out.pages += 1
        out.warnings.extend(page.warnings)
        if page.truncated:
            out.complete = False
        rows = page.records[:remaining]
        if any(row.source_key != query.source_key for row in rows):
            raise ValueError("Adapter returned wrong source")
        if rows:
            stored = await store(rows)
            out.record_ids.update(stored.record_ids)
            out.eligible_ids.update(stored.eligible_ids)
            out.seen_external_ids.update(r.external_id for r in rows)
        remaining -= len(rows)
        if len(page.records) > len(rows) or (remaining == 0 and page.next_cursor):
            out.complete = False
            out.warnings.append("Record budget exhausted")
            break
        if not page.next_cursor:
            if out.total is not None and len(out.seen_external_ids) != out.total:
                out.complete = False
                out.warnings.append("Unique record count differs from source total")
            break
        if not page.records or page.next_cursor in seen_cursors:
            out.complete = False
            out.warnings.append("Empty page or repeated cursor")
            break
        seen_cursors.add(page.next_cursor)
        cursor = page.next_cursor
    else:
        out.complete = False
        out.warnings.append("Page budget exhausted")
    if out.record_ids - out.eligible_ids:
        out.complete = False
        out.warnings.append("Some records not available at snapshot cutoff")
    return out
