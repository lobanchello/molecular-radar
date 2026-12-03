"""Public DailyMed SPL labels. Use fixed API paths and keep package dimensions."""

import hashlib
import json
import re
from datetime import datetime
from decimal import Decimal
from uuid import UUID
from xml.etree import ElementTree

from .errors import RecordNotFound, SourceProtocolError
from .schemas import AdapterCapabilities, RawSourceRecord, SearchPage, conservative_date

HOST = "https://dailymed.nlm.nih.gov"
BASE = HOST + "/dailymed/services/v2/spls"
NS = {"s": "urn:hl7-org:v3"}
SECTION_CODES = {
    "34067-9": "indications",
    "34068-7": "dosage",
    "34069-5": "supply",
    "34084-4": "adverse_reactions",
    "43679-0": "mechanism",
}
DAILY_DOSE = re.compile(
    r"\b(?:dosage|dose) for adults is (?P<dose>\d+(?:\.\d+)?) "
    r"(?P<unit>mg|mcg|g)(?: orally)?,? (?P<times>once|twice) daily\b",
    re.IGNORECASE,
)


def text_at(node, path):
    return node.findtext(path, namespaces=NS) or ""


def attributes_at(node, path):
    target = node.find(path, NS)
    return target.attrib if target is not None else {}


def clean_text(node):
    return " ".join(" ".join(node.itertext()).split())


def quantity(node):
    numerator = attributes_at(node, "s:quantity/s:numerator")
    denominator = attributes_at(node, "s:quantity/s:denominator")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", numerator.get("value", "")):
        return None, None
    if denominator.get("value") != "1":
        return None, None
    value = Decimal(numerator["value"])
    return (value, numerator.get("unit")) if value > 0 else (None, None)


def label_products(root):
    for node in root.findall(".//s:manufacturedProduct/s:manufacturedProduct", NS):
        active = [
            x
            for x in node.findall("s:ingredient", NS)
            if x.get("classCode", "").startswith("ACT")
        ]
        if len(active) != 1:
            continue
        ingredient = active[0]
        generic = text_at(
            ingredient, "s:ingredientSubstance/s:activeMoiety/s:activeMoiety/s:name"
        ) or text_at(ingredient, "s:ingredientSubstance/s:name")
        strength, unit = quantity(ingredient)
        basis = attributes_at(ingredient, "s:quantity/s:denominator").get("unit")
        if (
            not generic
            or strength is None
            or unit not in {"mg", "ug", "g"}
            or basis not in {"1", "mL"}
        ):
            continue
        packages = []
        for container in node.findall("s:asContent", NS):
            count, pack_unit = quantity(container)
            code = attributes_at(container, "s:containerPackagedProduct/s:code").get(
                "code"
            )
            if count is not None and pack_unit == basis and code:
                packages.append(
                    {
                        "ndc": code,
                        "count": format(count, "f"),
                        "container_unit": pack_unit,
                        "total_active": format(strength * count, "f"),
                    }
                )
        yield {
            "brand": text_at(node, "s:name"),
            "ingredient": generic,
            "form": attributes_at(node, "s:formCode").get("displayName"),
            "strength": format(strength, "f"),
            "unit": unit,
            "basis": basis,
            "packages": packages,
        }


def parse_label(data, set_id):
    # SPL is UTF-8. Reject DTDs/entities before parsing and bound both bytes and text.
    if (
        len(data) > 3_000_000
        or re.search(rb"<!\s*(?:DOCTYPE|ENTITY)", data, re.IGNORECASE)
        or b"\x00" in data
    ):
        raise SourceProtocolError("Unsupported SPL document")
    try:
        root = ElementTree.fromstring(data)
        if UUID(attributes_at(root, "s:setId").get("root", "")) != set_id:
            raise ValueError
        raw_date = attributes_at(root, "s:effectiveTime").get("value", "")
        if not re.fullmatch(r"[0-9]{8}", raw_date):
            raise ValueError
        published, precision = conservative_date(
            f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}"
        )
        if published is None:
            raise ValueError
    except (ElementTree.ParseError, ValueError):
        raise SourceProtocolError("Invalid DailyMed label") from None
    sections = {}
    doses = []
    for section in root.findall(".//s:section", NS):
        field = SECTION_CODES.get(attributes_at(section, "s:code").get("code"))
        heading = (
            clean_text(section.find("s:title", NS))
            if section.find("s:title", NS) is not None
            else ""
        )
        if re.search(
            r"\bRecommended (?:Dosage|Dose) and Administration\b",
            heading,
            re.IGNORECASE,
        ):
            field = "dosage"
        article = section.find("s:text", NS)
        if field is None or article is None:
            continue
        excerpt = clean_text(article)[:20000]
        if excerpt:
            sections.setdefault(field, []).append(excerpt)
        if field == "dosage":
            for paragraph in article.findall("s:paragraph", NS):
                quote = clean_text(paragraph)
                if match := DAILY_DOSE.search(quote):
                    times = 2 if match["times"].casefold() == "twice" else 1
                    doses.append(
                        {
                            "value": format(Decimal(match["dose"]) * times, "f"),
                            "unit": match["unit"].lower(),
                            "quote": quote,
                            "scope": "Взрослые, доза по инструкции США",
                        }
                    )
    payload = {
        "format": "dailymed_spl",
        "set_id": str(set_id),
        "effective_date": published.date().isoformat(),
        "products": list(label_products(root)),
        "sections": sections,
        "adult_daily_doses": doses,
        "original_sha256": hashlib.sha256(data).hexdigest(),
    }
    # Keep searchable excerpts intact and pack quantities in a stable representation.
    content = "\n".join(
        [
            *(
                json.dumps(p, ensure_ascii=False, sort_keys=True)
                for p in payload["products"]
            ),
            *(item for fragments in sections.values() for item in fragments),
        ]
    )
    if not content.strip():
        raise SourceProtocolError("Empty DailyMed label")
    return RawSourceRecord(
        source_key="dailymed",
        external_id=str(set_id),
        url=f"{HOST}/dailymed/drugInfo.cfm?setid={set_id}",
        title="DailyMed · " + clean_text(root.find("s:title", NS))
        if root.find("s:title", NS) is not None
        else "DailyMed",
        publisher="DailyMed / NLM",
        updated_at=published,
        content=content,
        raw_payload=payload,
        date_precision={"updated_at": precision, "published_at": "unknown"},
    )


class DailyMedAdapter:
    key = "dailymed"
    version = "1.0"
    capabilities = AdapterCapabilities(purpose="enrichment")

    def __init__(self, http):
        self.http = http

    async def search(self, query, cursor=None):
        if not query.molecule_terms or cursor is not None:
            raise SourceProtocolError("DailyMed requires a bounded drug-name search")
        data = await self.http.json(
            BASE + ".json",
            params={
                "drug_name": query.molecule_terms[0],
                "pagesize": min(query.limit, 2),
            },
        )
        try:
            identifiers = {
                UUID(item["setid"]): item.get("published_date") for item in data["data"]
            }
            total = int(data["metadata"]["total_elements"])
        except (ValueError, KeyError, TypeError):
            raise SourceProtocolError("Invalid DailyMed search response") from None
        labels, warnings = [], []
        for set_id, listing_date in list(identifiers.items())[:2]:
            try:
                label = await self.fetch(str(set_id))
            except (SourceProtocolError, RecordNotFound):
                warnings.append("DailyMed label could not be read")
                continue
            if listing_date:
                try:
                    iso_date = (
                        datetime.strptime(listing_date, "%b %d, %Y").date().isoformat()
                    )
                    published, precision = conservative_date(iso_date)
                    label = label.model_copy(
                        update={
                            "published_at": published,
                            "date_precision": {
                                **label.date_precision,
                                "published_at": precision,
                            },
                        }
                    )
                except ValueError:
                    warnings.append("DailyMed publication date is unknown")
            labels.append(label)
        return SearchPage(
            records=tuple(labels),
            total=total,
            truncated=total > len(labels),
            warnings=tuple(warnings),
        )

    async def fetch(self, external_id):
        try:
            set_id = UUID(external_id)
        except (ValueError, TypeError):
            raise SourceProtocolError("Invalid DailyMed label identifier") from None
        return parse_label(await self.http.get(f"{BASE}/{set_id}.xml"), set_id)
