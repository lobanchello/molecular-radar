import json
import re

from .errors import SourceProtocolError
from .schemas import AdapterCapabilities, RawSourceRecord, SearchPage, conservative_date

BASE = "https://clinicaltrials.gov/api/v2/studies"


def parse_study(data):
    try:
        protocol = data["protocolSection"]
        ident = protocol["identificationModule"]
        sid = ident["nctId"]
        if not re.fullmatch(r"NCT\d{8}", sid):
            raise ValueError()
        status = protocol.get("statusModule", {})
        pr = status.get("studyFirstPostDateStruct", {}).get("date")
        ur = status.get("lastUpdatePostDateStruct", {}).get("date")
        pub, pp = conservative_date(pr)
        upd, up = conservative_date(ur)
        return RawSourceRecord(
            source_key="clinicaltrials",
            external_id=sid,
            url=f"https://clinicaltrials.gov/study/{sid}",
            title=ident.get("briefTitle"),
            publisher="ClinicalTrials.gov",
            published_at=pub,
            updated_at=upd,
            date_precision={
                "published_at": pp,
                "updated_at": up,
                "published_raw": pr,
                "updated_raw": ur,
            },
            content=json.dumps(data, ensure_ascii=False, sort_keys=True),
            raw_payload=data,
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        raise SourceProtocolError("Malformed clinical study") from None


class ClinicalTrialsAdapter:
    key = "clinicaltrials"
    version = "1.1"
    capabilities = AdapterCapabilities()

    def __init__(self, http):
        self.http = http

    async def search(self, query, cursor=None):
        params = {"format": "json", "pageSize": query.page_size, "countTotal": "true"}
        params["query.cond" if query.purpose == "discovery" else "query.term"] = (
            query.expression
        )
        names = {"US": "United States", "CN": "China", "JP": "Japan"}
        locations = [f"AREA[LocationCountry]\"{names[c]}\"" for c in dict.fromkeys(query.countries) if c in names]
        if locations and all(c in names for c in query.countries):
            params["filter.advanced"] = " OR ".join(locations)
        if cursor:
            params["pageToken"] = cursor
        # Study-start filters would exclude later results and events.
        data = await self.http.json(BASE, params=params)
        if not isinstance(data.get("studies"), list):
            raise SourceProtocolError("Missing studies array")
        return SearchPage(
            records=tuple(parse_study(row) for row in data["studies"]),
            next_cursor=data.get("nextPageToken") or None,
            total=data.get("totalCount"),
        )

    async def fetch(self, external_id):
        if not re.fullmatch(r"NCT\d{8}", external_id):
            raise SourceProtocolError("Invalid NCT identifier")
        record = parse_study(await self.http.json(f"{BASE}/{external_id}"))
        if record.external_id != external_id:
            raise SourceProtocolError("Wrong study identifier")
        return record
