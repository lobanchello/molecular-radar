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


def research_code(value):
    """Recognize bounded investigational codes such as SPR-001 or CRN 04894."""
    import re

    match = re.fullmatch(r"([a-z]{2,10})[ -]?([0-9]{2,9}[a-z]?)", canonical_text(value))
    return "".join(match.groups()) if match else None


def candidate_pattern(values):
    """Whole names and numeric research codes, never a substring of a different drug."""
    import re

    options = set()
    for value in values:
        term = canonical_text(value)
        if not term:
            continue
        if code := research_code(term):
            prefix, suffix = re.fullmatch(r"([a-z]+)(.+)", code).groups()
            options.add(re.escape(prefix) + r"[ -]?" + re.escape(suffix))
        else:
            options.add(r"\s+".join(map(re.escape, term.split())))
    return re.compile(r"(?<!\w)(?:" + "|".join(sorted(options)) + r")(?!\w)" if options else r"(?!)")
