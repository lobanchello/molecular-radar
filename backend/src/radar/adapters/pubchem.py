import json
import re
from urllib.parse import quote

from .errors import RecordNotFound, SourceProtocolError
from .schemas import AdapterCapabilities, RawSourceRecord, SearchPage

BASE = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound"
PROPS = "MolecularFormula,MolecularWeight,InChIKey,IUPACName"


class PubChemAdapter:
    key = "pubchem"
    version = "1.0"
    capabilities = AdapterCapabilities(purpose="enrichment")

    def __init__(self, http):
        self.http = http

    def _parse(self, data):
        try:
            return tuple(
                RawSourceRecord(
                    source_key=self.key,
                    external_id=str(row["CID"]),
                    url=f"https://pubchem.ncbi.nlm.nih.gov/compound/{int(row['CID'])}",
                    publisher="PubChem",
                    title=row.get("IUPACName"),
                    content=json.dumps(row, ensure_ascii=False, sort_keys=True),
                    raw_payload=row,
                    date_precision={"published_at": "unknown", "updated_at": "unknown"},
                )
                for row in data["PropertyTable"]["Properties"]
            )
        except (TypeError, KeyError, ValueError):
            raise SourceProtocolError("Malformed PubChem response") from None

    async def search(self, query, cursor=None):
        if cursor is not None or len(query.molecule_terms) != 1:
            raise SourceProtocolError("PubChem requires exactly one molecule name")
        try:
            data = await self.http.json(
                f"{BASE}/name/{quote(query.molecule_terms[0], safe='')}/property/{PROPS}/JSON"
            )
        except RecordNotFound as exc:
            if not exc.confirmed_empty:
                raise
            return SearchPage(total=0)
        rows = self._parse(data)
        return SearchPage(records=rows, total=len(rows))

    async def fetch(self, external_id):
        if not re.fullmatch(r"\d+", external_id):
            raise SourceProtocolError("Invalid PubChem CID")
        rows = self._parse(
            await self.http.json(f"{BASE}/cid/{external_id}/property/{PROPS}/JSON")
        )
        if len(rows) != 1 or rows[0].external_id != external_id:
            raise SourceProtocolError("Unexpected PubChem CID")
        return rows[0]
