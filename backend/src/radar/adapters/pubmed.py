import re
from xml.etree import ElementTree as ET

from .errors import SourceProtocolError
from .schemas import AdapterCapabilities, RawSourceRecord, SearchPage, conservative_date

BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
MONTHS = {
    m.lower(): i
    for i, m in enumerate(
        [
            "Jan",
            "Feb",
            "Mar",
            "Apr",
            "May",
            "Jun",
            "Jul",
            "Aug",
            "Sep",
            "Oct",
            "Nov",
            "Dec",
        ],
        1,
    )
}


def _text(node):
    return "".join(node.itertext()).strip() if node is not None else ""


def _date(node):
    if node is None:
        return None, "unknown", None
    y, m, d = (node.findtext(k) for k in ("Year", "Month", "Day"))
    if not y:
        return None, "unknown", node.findtext("MedlineDate")
    try:
        month = int(m) if m and m.isdigit() else MONTHS.get((m or "")[:3].lower())
        if m and month is None:
            return None, "unknown", f"{y} {m}"
        raw = (
            f"{y}-{month:02d}-{int(d):02d}"
            if month and d
            else f"{y}-{month:02d}"
            if month
            else y
        )
    except (ValueError, TypeError):
        return None, "unknown", None
    dt, precision = conservative_date(raw)
    return dt, precision, raw


def parse_articles(body):
    # Strict UTF-8 only; strip the harmless external DTD, reject all entity declarations.
    try:
        text = body.decode("utf-8-sig")
        if (
            re.search(r"<!ENTITY\s|<!DOCTYPE[^>]*\[", text, re.IGNORECASE)
            or "\x00" in text
        ):
            raise ValueError()
        root = ET.fromstring(text)
    except (ET.ParseError, UnicodeError, ValueError):
        raise SourceProtocolError("Invalid or unsafe PubMed XML") from None
    if root.tag != "PubmedArticleSet" or root.find(".//ERROR") is not None:
        raise SourceProtocolError("Unexpected PubMed XML")
    records = []
    for node in root:
        med = node.find("MedlineCitation")
        if (
            node.tag != "PubmedArticle"
            or med is None
            or not re.fullmatch(r"\d+", med.findtext("PMID") or "")
        ):
            raise SourceProtocolError("Unsupported PubMed record or missing PMID")
        pmid = med.findtext("PMID")
        title = _text(med.find("Article/ArticleTitle"))
        abstract = "\n".join(
            (f"{n.get('Label')}: " if n.get("Label") else "") + _text(n)
            for n in med.findall("Article/Abstract/AbstractText")
        )
        pub, pp, raw = _date(med.find("Article/Journal/JournalIssue/PubDate"))
        electronic, ep, eraw = _date(med.find("Article/ArticleDate"))
        if electronic is not None and (pub is None or electronic < pub):
            pub, pp, raw = electronic, ep, eraw
        upd, up, uraw = _date(med.find("DateRevised"))
        doi = next(
            (
                _text(n)
                for n in node.findall("PubmedData/ArticleIdList/ArticleId")
                if n.get("IdType") == "doi"
            ),
            None,
        )
        xml = ET.tostring(node, encoding="unicode")
        records.append(
            RawSourceRecord(
                source_key="pubmed",
                external_id=pmid,
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                title=title or None,
                publisher="PubMed",
                published_at=pub,
                updated_at=upd,
                date_precision={
                    "published_at": pp,
                    "updated_at": up,
                    "published_raw": raw,
                    "updated_raw": uraw,
                },
                content="\n".join(x for x in (title, abstract) if x) or xml,
                raw_payload={
                    "xml": xml,
                    "doi": doi,
                    "title": title,
                    "abstract": abstract,
                },
            )
        )
    return tuple(records)


class PubMedAdapter:
    key = "pubmed"
    version = "1.0"
    capabilities = AdapterCapabilities()

    def __init__(self, http, email=None):
        self.http = http
        self.contact = {"tool": "molecular_radar"}
        if email:
            self.contact["email"] = email

    async def _fetch_many(self, ids):
        if not ids or any(not re.fullmatch(r"\d+", x) for x in ids):
            raise SourceProtocolError("Invalid PMID list")
        body = await self.http.get(
            f"{BASE}/efetch.fcgi",
            params={
                "db": "pubmed",
                "id": ",".join(ids),
                "retmode": "xml",
                **self.contact,
            },
        )
        records = parse_articles(body)
        if {r.external_id for r in records} != set(ids):
            raise SourceProtocolError("Incomplete PubMed batch")
        return records

    async def search(self, query, cursor=None):
        offset = int(cursor or "0")
        if not 0 <= offset < 10000:
            raise SourceProtocolError("PubMed offset outside supported window")
        data = await self.http.json(
            f"{BASE}/esearch.fcgi",
            params={
                "db": "pubmed",
                "term": query.expression,
                "retmode": "json",
                "retstart": offset,
                "retmax": min(query.page_size, 10000 - offset),
                "sort": "pub_date",
                **self.contact,
            },
        )
        try:
            search = data["esearchresult"]
            total, ids = int(search["count"]), search["idlist"]
            if (
                not isinstance(ids, list)
                or total < 0
                or search.get("errorlist")
                or search.get("warninglist")
            ):
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise SourceProtocolError("Malformed or uncertain PubMed search") from None
        if not ids and total > offset:
            raise SourceProtocolError("Incomplete PubMed page")
        records = await self._fetch_many(ids) if ids else ()
        end = offset + len(ids)
        return SearchPage(
            records=records,
            total=total,
            next_cursor=str(end) if end < min(total, 10000) else None,
            truncated=end >= 10000 and total > end,
            warnings=("PubMed 10000-record window",) if total > 10000 else (),
        )

    async def fetch(self, external_id):
        return (await self._fetch_many([external_id]))[0]
