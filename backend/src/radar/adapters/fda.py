import json
import re

from .errors import RecordNotFound, SourceProtocolError
from .schemas import AdapterCapabilities, RawSourceRecord, SearchPage

BASE = "https://api.fda.gov/drug/drugsfda.json"


def parse_application(data):
    number = data.get("application_number", "")
    if not re.fullmatch(r"(NDA|ANDA|BLA)\d+", number):
        raise SourceProtocolError("Invalid FDA application number")
    return RawSourceRecord(
        source_key="fda",
        external_id=number,
        url=f"https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo={re.sub(r'^[A-Z]+', '', number)}",
        title=number,
        publisher="Drugs@FDA / openFDA",
        content=json.dumps(data, sort_keys=True, ensure_ascii=False),
        raw_payload=data,
        date_precision={"published_at": "unknown", "updated_at": "unknown"},
    )


class FDAAdapter:
    key = "fda"
    version = "1.0"
    capabilities = AdapterCapabilities(purpose="enrichment")

    def __init__(self, http):
        self.http = http

    async def search(self, query, cursor=None):
        if not query.molecule_terms:
            raise SourceProtocolError("FDA search requires molecule names")

        def quoted(term):
            return '"' + term.replace("\\", "\\\\").replace('"', '\\"') + '"'

        expression = " OR ".join(
            f"(products.active_ingredients.name:{quoted(t)} OR products.brand_name:{quoted(t)})"
            for t in query.molecule_terms
        )
        offset = int(cursor or "0")
        if not 0 <= offset <= 25000:
            raise SourceProtocolError("FDA offset outside supported window")
        try:
            data = await self.http.json(
                BASE,
                params={"search": expression, "limit": query.page_size, "skip": offset},
            )
        except RecordNotFound as exc:
            if not exc.confirmed_empty or offset:
                raise SourceProtocolError("FDA page disappeared") from None
            return SearchPage(total=0)
        try:
            total = int(data["meta"]["results"]["total"])
            records = tuple(parse_application(row) for row in data["results"])
        except (KeyError, ValueError, TypeError):
            raise SourceProtocolError("Malformed FDA response") from None
        end = offset + len(records)
        if not records and total > offset:
            raise SourceProtocolError("Incomplete FDA page")
        return SearchPage(
            records=records,
            total=total,
            next_cursor=str(end) if end < total and end <= 25000 else None,
            truncated=end < total and end > 25000,
        )

    async def fetch(self, external_id):
        if not re.fullmatch(r"(NDA|ANDA|BLA)\d+", external_id):
            raise SourceProtocolError("Invalid FDA identifier")
        data = await self.http.json(
            BASE, params={"search": f'application_number:"{external_id}"', "limit": 1}
        )
        rows = data.get("results", [])
        if len(rows) != 1:
            raise RecordNotFound("Application not found")
        result = parse_application(rows[0])
        if result.external_id != external_id:
            raise SourceProtocolError("Wrong FDA application identifier")
        return result
