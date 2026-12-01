"""Only explicitly supplied trusted import batches; never infer coverage."""

from .errors import RecordNotFound, UnsupportedOperation
from .schemas import AdapterCapabilities, SearchPage


class ManualImportAdapter:
    version = "1.0"
    capabilities = AdapterCapabilities(
        search=False, requires_manual_import=True, purpose="manual"
    )

    def __init__(self, key, records=()):
        self.key = key
        self.records = tuple(records)
        if any(r.source_key != key for r in self.records):
            raise ValueError("Manual import source mismatch")

    async def search(self, query, cursor=None):
        raise UnsupportedOperation("Manual source has no automatic search")

    def batch(self):
        return SearchPage(
            records=self.records,
            truncated=True,
            warnings=("Manual batch; coverage not verified",),
        )

    async def fetch(self, external_id):
        rows = [r for r in self.records if r.external_id == external_id]
        if len(rows) != 1:
            raise RecordNotFound("Manual record absent or ambiguous")
        return rows[0]
