"""Conservative candidate lookup. Similarity does not authorize a merge."""

import unicodedata


def canonical_text(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def match_aliases(value, dictionary):
    key = canonical_text(value)
    return [
        row["name"]
        for row in dictionary
        if key in {canonical_text(x) for x in [row["name"], *row.get("aliases", [])]}
    ]


def match_identifier(system, value, dictionary):
    # InChIKey/UNII/CAS/PubChem are exact after basic casing/whitespace.
    key = value.strip().upper()
    return [
        row["name"]
        for row in dictionary
        if str(row.get("identifiers", {}).get(system, "")).strip().upper() == key
        and key
    ]
