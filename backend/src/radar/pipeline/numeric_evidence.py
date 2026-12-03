"""Conservative comparison of numeric facts in statements and exact quotations."""

import json
import re
from datetime import date
from decimal import Decimal
from unicodedata import normalize

# A comma followed by three digits can indicate either grouping or a decimal.
# Unless grouping is explicit, this representation is only comparable to itself.
NUMBER = r"[+\-−]?(?:[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+(?:[.,][0-9]+)?|[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:[.,][0-9]+)?)"
UNIT = r"(?:%|percent|процент(?:а|ов)?|ммоль|mmol|нмоль|nmol|мкмоль|µmol|μmol|umol|mcg|[µμ]g|мкг|mg|мг|ng|нг|dl|дл|kg|кг|ml|мл|g|г|l|л)(?:\s*/\s*(?:kg|кг|ml|мл|dl|дл|l|л|day|сут(?:ки)?|день))?(?![\w/])"
IDENTIFIER = r"\b(?:NCT\d{8}|ChiCTR[\w-]*\d[\w-]*|jRCT[\w-]*\d[\w-]*|(?:NDA|ANDA|BLA|UMIN|PMID|PMC)[ -]?\d{4,}|[A-Z]{2,}-?\d{2,}[A-Z0-9]*)\b"
DATE = r"\b(?:\d{4}-\d{2}-\d{2}|\d{2}\.\d{2}\.\d{4})\b"
PHASE = r"\b(?:phase|фаз[аыиеу])\s*(?:early\s+|ранняя\s+)?(?P<phase_value>IV|III|II|I|[1-4])(?:\s*[/–-]\s*(?P<phase_end>IV|III|II|I|[1-4]))?(?!\w)"
RANGE = rf"(?P<from>{NUMBER})\s*(?:[–—-]\s*|(?:\bto|\bдо)\s+)(?P<to>{NUMBER})"
ATOM = re.compile(
    rf"(?P<date>{DATE})|(?P<phase>{PHASE})|(?P<id>{IDENTIFIER})"
    rf"|(?<![\w.,])(?:{RANGE}(?:\s*(?P<range_unit>{UNIT}))?"
    rf"|(?:(?P<compare><=|>=|≤|≥|<|>)\s*)?(?P<number>{NUMBER})(?:\s*(?P<unit>{UNIT}))?)"
    r"(?!\w|[.,][0-9])",
    re.IGNORECASE,
)
UNIT_NAMES = {
    "процент": "%",
    "процента": "%",
    "процентов": "%",
    "percent": "%",
    "ммоль": "mmol",
    "нмоль": "nmol",
    "мкмоль": "μmol",
    "umol": "μmol",
    "mcg": "μg",
    "мкг": "μg",
    "мг": "mg",
    "нг": "ng",
    "дл": "dl",
    "кг": "kg",
    "мл": "ml",
    "г": "g",
    "л": "l",
    "сут": "day",
    "сутки": "day",
    "день": "day",
}
PHASES = {"i": "1", "ii": "2", "iii": "3", "iv": "4"}


def decimal_value(token):
    token = re.sub(r"[ \u00a0\u202f]", "", token.strip()).replace("−", "-")
    if re.fullmatch(r"[+-]?[1-9][0-9]{0,2},[0-9]{3}", token):
        return None
    if re.fullmatch(r"[+-]?[1-9][0-9]{0,2}(?:,[0-9]{3})+(?:\.[0-9]+)?", token):
        return Decimal(token.replace(",", ""))
    if not re.fullmatch(r"[+-]?[0-9]+(?:[.,][0-9]+)?", token):
        return None
    return Decimal(token.replace(",", "."))


def number_key(token):
    value = decimal_value(token)
    return value if value is not None else token.strip().replace("−", "-").lstrip("+")


def unit_key(unit):
    if not unit:
        return None
    parts = re.sub(r"\s+", "", normalize("NFKC", unit).casefold()).split("/")
    return "/".join(UNIT_NAMES.get(part, part) for part in parts)


def numeric_facts(text):
    facts = set()
    for match in ATOM.finditer(text):
        if match["date"]:
            raw = match["date"]
            try:
                if "." in raw:
                    day, month, year = raw.split(".")
                    raw = f"{year}-{month}-{day}"
                raw = date.fromisoformat(raw).isoformat()
            except ValueError:
                pass
            facts.add(("date", raw))
        elif match["phase"]:
            start, end = (
                match["phase_value"].lower(),
                (match["phase_end"] or "").lower(),
            )
            facts.add(
                (
                    "phase",
                    PHASES.get(start, start),
                    PHASES.get(end, end),
                    "early" in match["phase"].casefold()
                    or "ранняя" in match["phase"].casefold(),
                )
            )
        elif match["id"]:
            facts.add(("id", re.sub(r"[ -]", "", match["id"]).upper()))
        elif match["from"]:
            facts.add(
                (
                    "range",
                    number_key(match["from"]),
                    number_key(match["to"]),
                    unit_key(match["range_unit"]),
                )
            )
        else:
            operator = {"≤": "<=", "≥": ">="}.get(match["compare"], match["compare"])
            facts.add(
                (
                    "number",
                    number_key(match["number"]),
                    unit_key(match["unit"]),
                    operator,
                )
            )
    return facts


def registry_numeric_facts(quote):
    """Recognize measurement/unit pairs in a complete verbatim registry outcome."""
    try:
        obj = json.loads(quote)
    except (ValueError, TypeError):
        return set()
    if not isinstance(obj, dict) or not isinstance(obj.get("title"), str):
        return set()
    unit = obj.get("unitOfMeasure")
    if not isinstance(unit, str) or not re.fullmatch(UNIT, unit.strip(), re.I):
        return set()
    def entries(value):
        return value if isinstance(value, list) else []

    groups = {g["id"] for g in entries(obj.get("groups"))
              if isinstance(g, dict) and isinstance(g.get("id"), str) and g.get("title")}
    facts = set()
    for klass in entries(obj.get("classes")):
        if not isinstance(klass, dict):
            continue
        for category in entries(klass.get("categories")):
            if not isinstance(category, dict):
                continue
            for measurement in entries(category.get("measurements")):
                if (not isinstance(measurement, dict) or not isinstance(measurement.get("groupId"), str)
                    or measurement["groupId"] not in groups):
                    continue
                value = measurement.get("value")
                if isinstance(value, str) and re.fullmatch(NUMBER, value.strip()):
                    facts.add(("number", number_key(value), unit_key(unit), None))
    return facts


def supports_numbers(claim):
    refs = claim.get("evidence", [])
    text = claim["statement"]
    # Only UUIDs already present in the claim's own structured references.
    for ref in refs:
        rid = str(ref.get("source_record_id") or "")
        if re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", rid):
            text = text.replace(rid, "")
    statement = numeric_facts(text)
    evidence = set().union(
        *((numeric_facts(ref["quote"]) | registry_numeric_facts(ref["quote"])) for ref in refs)
    )
    return statement <= evidence


def quoted_scalar(value, quotes):
    """Match an extracted scalar without treating a date, range, p-value or ID as a value."""
    if not isinstance(value, str) or not re.fullmatch(NUMBER, value.strip()):
        return False
    expected = number_key(value)
    return any(
        fact[0] == "number" and fact[1] == expected and fact[-1] is None
        for quote in quotes
        for fact in numeric_facts(quote)
    )
