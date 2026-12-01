from datetime import UTC
from urllib.parse import urlsplit

from radar.core.exceptions.sources import SourceDisabledError, SourceNotFoundError
from radar.core.security.principal import CurrentUser
from radar.repositories.source_records import SourceRecordRepository
from radar.repositories.sources import SourceRepository
from radar.schemas.sources import ImportRequest, ImportResult

from ._common import digest, mixed_dump, operation, require, require_valid
from .access import require_admin


class ImportService:
    def __init__(self, session):
        self.session = session
        self.sources = SourceRepository(session)
        self.records = SourceRecordRepository(session)

    def _validate_record(self, record):
        parsed = urlsplit(record.url)
        require_valid(
            parsed.scheme in {"http", "https"} and bool(parsed.hostname),
            "Source URL must be HTTP(S).",
        )
        for value in (record.published_at, record.updated_at):
            require_valid(
                value is None or value.utcoffset() is not None,
                "Source timestamps require timezone.",
            )

    def _calculate_content_hash(self, data):
        return digest(
            {
                k: (v.astimezone(UTC).isoformat() if hasattr(v, "astimezone") else v)
                for k, v in data.items()
                if k
                not in {
                    "source_id",
                    "external_id",
                    "fetched_at",
                    "artifact_path",
                    "content_hash",
                }
            }
        )

    def _normalize_record(self, source_id, record):
        self._validate_record(record)
        data = mixed_dump(record, ("raw_payload", "date_precision"))
        data["date_precision"] = data["date_precision"] or {}
        data["source_id"] = source_id
        data["content_hash"] = self._calculate_content_hash(data)
        return data

    @operation
    async def _import_records_internal(self, payload: ImportRequest):
        source = require(
            await self.sources.get_by_id(payload.source_id), SourceNotFoundError
        )
        if not source.enabled:
            raise SourceDisabledError()
        data = [self._normalize_record(source.id, r) for r in payload.records]
        results = await self.records.bulk_insert(data)
        inserted = sum((created for _, created in results))
        return ImportResult(
            source_id=source.id,
            inserted=inserted,
            duplicates=len(results) - inserted,
            record_ids=[r.id for r, _ in results],
        )

    @operation
    async def import_records(
        self, payload: ImportRequest, *, current_user: CurrentUser
    ):
        require_admin(current_user)
        return await self._import_records_internal(payload)
