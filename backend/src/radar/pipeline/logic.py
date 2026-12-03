"""Pure, deterministic discovery rules. Unknown facts are not negative facts."""

import json
import re
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from uuid import UUID, uuid5

from radar.normalization.identifiers import (
    candidate_pattern,
    canonical_text,
    research_code,
)

VERSION = "radar-release-3.6"
REPLAYABLE_PIPELINE_VERSIONS = frozenset({
    "radar-release-1", "radar-release-1.1", "radar-release-2", "radar-release-3",
    "radar-release-3.1", "radar-release-3.2", "radar-release-3.3", "radar-release-3.4", VERSION,
})
NAMESPACE = UUID("7db00e40-22e8-44b9-9ac4-1e1dc67237e5")
COUNTRIES = {"United States": "US", "Japan": "JP", "China": "CN"}
CLINICAL = {
    "protocol_published",
    "recruitment_started",
    "first_human_data",
    "target_study_started",
    "interim_results",
    "final_results",
    "suspended",
    "terminated",
}
REGULATORY = {
    "application_submitted",
    "application_accepted",
    "approved",
    "indication_added",
    "rejected",
    "withdrawn",
}
KINDS = CLINICAL | REGULATORY | {"administrative_update"}
PRODUCT_TYPES = {"small_molecule", "biologic", "cell", "gene", "other", "unknown"}
PHASES = {
    "EARLY_PHASE1": "early_I",
    "PHASE1": "I",
    "PHASE2": "II",
    "PHASE3": "III",
    "PHASE4": "IV",
    "NA": "NA",
}


def canonical_json(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def digest(value):
    return sha256(canonical_json(value).encode()).hexdigest()


def stable_id(*parts):
    return uuid5(NAMESPACE, canonical_json([str(p) for p in parts]))


def parse_date(raw):
    if not raw:
        return None, "unknown"
    try:
        if re.fullmatch(r"\d{4}", raw):
            return date(int(raw), 1, 1), "year"
        if re.fullmatch(r"\d{4}-\d{2}", raw):
            return date.fromisoformat(raw + "-01"), "month"
        return date.fromisoformat(raw), "day"
    except (ValueError, TypeError):
        return None, "unknown"


def display_date(day, precision="day"):
    """Numeric Russian date at the precision the source states, never a padded one."""
    if day is None or precision == "unknown":
        return "дата не указана"
    if precision == "year":
        return f"{day.year} г."
    if precision == "month":
        return f"{day:%m.%Y}"
    return f"{day:%d.%m.%Y}"


def bounds(d, precision):
    if d is None or precision == "unknown":
        return None, None
    if precision == "year":
        return d.replace(month=1, day=1), d.replace(month=12, day=31)
    if precision == "month":
        return d.replace(day=1), d.replace(day=monthrange(d.year, d.month)[1])
    return d, d


def in_window(d, precision, publication, start, end, as_of):
    """Unknown dates enter only with a dated publication in the window, flagged."""
    if publication and publication > as_of:
        return False, False
    lo, hi = bounds(d, precision)
    if lo is None:
        return bool(publication and start <= publication <= end), True
    if lo > as_of or hi < start or lo > end:
        return False, False
    return True, lo < start or hi > end or hi > as_of


def phases(raw):
    """Preserve original raw phase, extract non-lossy tags separately."""
    if isinstance(raw, (list, tuple)):
        return "/".join(raw) or None, [PHASES[x] for x in raw if x in PHASES]
    if not raw:
        return None, []
    text = raw.upper().replace("PHASE", "").strip()
    tags = []
    for value in re.findall(r"\b(?:III|II|IV|I|[1-4])[AB]?\b", text):
        v = value.rstrip("AB")
        v = {"1": "I", "2": "II", "3": "III", "4": "IV"}.get(v, v)
        if v not in tags:
            tags.append(v)
    return raw, tags


def disease_terms(dictionary):
    return [
        dictionary["name_en"],
        dictionary.get("name", ""),
        *[alias["name"] for alias in dictionary.get("aliases", [])],
    ]


def disease_match(conditions, dictionary):
    # Do not match short abbreviations inside unrelated words or descriptions.
    terms = disease_terms(dictionary)
    for condition in conditions:
        c = canonical_text(condition)
        for term in terms:
            t = canonical_text(term)
            if t and (
                c == t
                or (len(t) >= 4 and re.search(r"[\u3400-\u9fff\u3040-\u30ff]", t) and t in c)
                or (len(t) >= 8 and re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", c))
            ):
                return True
    return False


def molecule_index(dictionary):
    index = {}

    for entry in dictionary:
        for value in [entry["name"], *entry.get("aliases", [])]:
            index.setdefault(research_code(value) or canonical_text(value), set()).add(entry["name"])
    return index


def canonical_candidate(name, aliases, dictionary, index=None):
    """Resolve unambiguous exact dictionary names and aliases."""
    # Callers resolving many names pass a prebuilt index instead of rebuilding it per name.
    if index is None:
        index = molecule_index(dictionary)

    def match(value):
        exact = index.get(research_code(value) or canonical_text(value), set())

        if exact:
            return exact

        compound = re.fullmatch(
            r"([^()]+)\s*\(([^()]+)\)",
            value.strip(),
        )

        if compound:
            left, right = (
                index.get(canonical_text(part), set()) for part in compound.groups()
            )

            if len(left) == 1 and left == right:
                return left

        return set()

    primary = match(name)

    if not primary and research_code(name):
        # Only structured aliases passed by the caller can identify an otherwise
        # unknown code. Ambiguous names and drug combinations stay separate.
        known_aliases = set().union(*(match(alias) for alias in aliases))
        if len(known_aliases) == 1:
            primary = known_aliases
    if len(primary) != 1:
        return name.strip()

    for alias in aliases:
        known = match(alias)

        if known and known != primary:
            return name.strip()

    return next(iter(primary))


# Route, form and regimen words that do not make a listed substance a new product.
BACKGROUND_QUALIFIERS = frozenset({
    "subcutaneous", "sc", "oral", "intravenous", "iv", "intramuscular", "im", "continuous", "infusion", "pump",
    "via", "injection", "injectable", "tablet", "tablets", "capsule", "capsules", "granules", "granule",
    "solution", "suspension", "conventional", "standard", "usual", "stable", "physiologic", "physiological",
    "replacement", "therapy", "treatment", "dose", "doses", "dosing", "regimen", "daily", "glucocorticoid",
    "glucocorticoids", "steroid", "steroids", "immediate", "release", "ir", "acetate", "sodium", "succinate",
    "phosphate", "and", "or", "plus", "with", "of", "the", "a",
})


def background_therapy(name, dictionary):
    """Listed substance when a name is only that substance plus route or form words."""
    text = canonical_text(name)
    found = None
    for entry in dictionary:
        terms = [canonical_text(x) for x in [entry["name"], *entry.get("aliases", [])] if x.strip()]
        pattern = candidate_pattern(terms)
        if pattern.search(text):
            found = found or entry["name"]
            text = pattern.sub(" ", text)
    if found is None:
        return None
    rest = [w for w in re.split(r"[^\w]+", text) if w and not re.fullmatch(r"\d+(?:mg|mcg|ml)?|mg|mcg|ml", w)]
    return found if all(w in BACKGROUND_QUALIFIERS for w in rest) else None


def fda_approval_observations(row, molecules, known=None, background=(), index=None):
    """Original Drugs@FDA approvals of an already identified candidate; no indication is inferred."""
    data = row.raw_payload
    number = data.get("application_number") or row.external_id
    products = [p for p in data.get("products") or [] if isinstance(p, dict)]
    ingredients, brands = [], []
    for product in products:
        ingredients.extend(
            str(a["name"]) for a in product.get("active_ingredients") or []
            if isinstance(a, dict) and a.get("name")
        )
        if product.get("brand_name"):
            brands.append(str(product["brand_name"]))
    originals = [
        s for s in data.get("submissions") or []
        if isinstance(s, dict) and s.get("submission_type") == "ORIG" and s.get("submission_status") == "AP"
    ]
    if not originals:
        return [], []
    if index is None:
        index = molecule_index(molecules)
    listed = {entry["name"] for entry in molecules}
    known = known or {}
    names = list(dict.fromkeys([*ingredients, *brands]))

    def resolve(value):
        name = canonical_candidate(value, [], molecules, index)
        if name in listed:
            return {name}
        return set(known.get(research_code(value) or canonical_text(value), ()))

    matched = set().union(*(resolve(value) for value in names)) if names else set()
    # A combination or a salt of another substance is not the candidate itself.
    foreign = {canonical_text(v) for v in ingredients if not resolve(v)}
    if len(matched) != 1 or foreign:
        if any(background_therapy(v, background) for v in ingredients):
            return [], [f"Известное вещество заместительной терапии, одобрение событием не выведено: {number}"]
        return [], [f"Заявка FDA не сопоставлена однозначно с кандидатом, событием не выведена: {number}"]
    candidate = next(iter(matched))
    if candidate not in listed and background_therapy(candidate, background):
        return [], [f"Известное вещество заместительной терапии, одобрение событием не выведено: {number}"]
    if not re.fullmatch(r"(?:NDA|BLA)\d+", number):
        return [], [f"Заявка FDA на воспроизведённый препарат, событием не выведена: {number} ({candidate})"]
    events, notes = [], []
    for submission in originals:
        raw = str(submission.get("submission_status_date") or "")
        try:
            day = date(int(raw[:4]), int(raw[4:6]), int(raw[6:8])) if re.fullmatch(r"\d{8}", raw) else None
        except ValueError:
            day = None
        if day is None:
            notes.append(f"Одобрение FDA без разборчивой даты, событием не выведено: {number}")
            continue
        quotes = (
            f'"submission_status": "AP", "submission_status_date": "{raw}", "submission_type": "ORIG"',
            f'"submission_status_date": "{raw}"',
        )
        events.append(EventObservation(
            str(row.id), candidate, "approved", "US", day, "day", day,
            f"Заявка {number}: одобрение FDA {display_date(day)} (первичная заявка).",
            "unknown", None, number, True,
            quote=next((q for q in quotes if q in row.content), None),
            aliases=names,
            product_type="biologic" if number.startswith("BLA") else "unknown",
        ))
    return events, notes


@dataclass
class StudyObservation:
    record_id: str
    source_id: str
    external_id: str
    candidate: str
    aliases: list[str] = field(default_factory=list)
    product_type: str = "unknown"
    phase: str | None = None
    phase_tags: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    protocol: str | None = None
    sponsor: str | None = None
    status: str | None = None
    design: dict = field(default_factory=dict)
    identifiers: list[str] = field(default_factory=list)
    enrollment: int | None = None


@dataclass
class EventObservation:
    record_id: str
    candidate: str
    kind: str
    country: str | None
    date: date | None
    precision: str
    publication: date | None
    summary: str
    signal: str = "unknown"
    study_external_id: str | None = None
    scope: str = ""
    review: bool = True
    quote: str | None = None
    aliases: list[str] = field(default_factory=list)
    product_type: str = "unknown"
    phase: str | None = None


def clinical_observations(row, dictionary, molecules, background=(), index=None):
    """Only actual posted dates; never infer recruitment or success from overall status."""
    p = row.raw_payload["protocolSection"]
    ident = p["identificationModule"]
    if ident["nctId"] != row.external_id or not disease_match(
        p.get("conditionsModule", {}).get("conditions", []), dictionary
    ):
        return [], [], ["Incidental or unresolved indication: " + row.external_id]
    dm = p.get("designModule", {})
    if dm.get("studyType") != "INTERVENTIONAL":
        return [], [], []
    am = p.get("armsInterventionsModule", {})
    arms = am.get("armGroups", [])
    interventions = am.get("interventions", [])
    by_label = {a.get("label"): a for a in arms}
    status = p.get("statusModule", {})
    phase, tags = phases(dm.get("phases", []))
    all_countries = {
        x.get("country")
        for x in p.get("contactsLocationsModule", {}).get("locations", [])
        if x.get("country")
    }
    countries = sorted({COUNTRIES[x] for x in all_countries if x in COUNTRIES})
    studies, events, notes = [], [], []
    if index is None:
        index = molecule_index(molecules)
    listed = {entry["name"] for entry in molecules}

    def replacement(intervention):
        # Named products from the molecule dictionary stay candidates even if the substance is listed.
        value = (intervention.get("name") or "").strip()
        if not value or not background:
            return None
        other = [str(x) for x in intervention.get("otherNames", []) if x]
        if canonical_candidate(value, other, molecules, index) in listed:
            return None
        return background_therapy(value, background)

    background_names = sorted(
        {(v.get("name") or "").strip() for v in interventions if replacement(v)}, key=canonical_text
    )
    investigational = [v for v in interventions if not replacement(v)]
    for i in interventions:
        raw_name = (i.get("name") or "").strip()
        labels = i.get("armGroupLabels") or []
        if not raw_name or i.get("type") not in {"DRUG", "BIOLOGICAL", "GENETIC"}:
            continue
        placebo_pair = re.fullmatch(r"(.+?)\s*/\s*placebo", raw_name, re.I)
        name = placebo_pair[1].strip() if placebo_pair else raw_name
        if re.search(r"\bplacebo\b", name, re.I):
            continue
        if replacement(i):
            # Kept in the study arms below; never promoted to a release candidate.
            notes.append(
                f"Известное вещество заместительной терапии, кандидатом не выведено: {raw_name} ({row.external_id})"
            )
            continue
        experiment = [label for label in labels if by_label.get(label, {}).get("type") == "EXPERIMENTAL"]
        placebo = [label for label in labels if by_label.get(label, {}).get("type") == "PLACEBO_COMPARATOR"]
        if placebo_pair:
            identity = candidate_pattern([name])
            if not placebo or not any(identity.search(canonical_text(label)) for label in experiment):
                notes.append(f"Intervention role requires review: {row.external_id}/{raw_name}")
                continue
        # A product can also be listed in a placebo arm when there is an
        # open-label extension. Its sole experimental arm identifies the
        # intervention without attributing exposure to placebo participants.
        sole_experiment = bool(experiment) and all(
            sum(label in (v.get("armGroupLabels") or []) for v in investigational) == 1 for label in experiment
        )
        if not sole_experiment or set(labels) - set(experiment) - set(placebo):
            notes.append(f"Intervention role requires review: {row.external_id}/{raw_name}")
            continue
        aliases = [str(x) for x in i.get("otherNames", []) if x]
        candidate = canonical_candidate(name, aliases, molecules, index)
        secondary = [x.get("id", "") for x in ident.get("secondaryIdInfos", [])]
        obs = StudyObservation(
            str(row.id),
            str(row.source_id),
            row.external_id,
            candidate,
            [name, *aliases],
            "gene" if i.get("type") == "GENETIC" else "unknown",
            phase,
            tags,
            countries,
            ident.get("orgStudyIdInfo", {}).get("id"),
            p.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name"),
            status.get("overallStatus"),
            {
                "study_type": dm.get("studyType"),
                "registry_design": dm,
                "registry_eligibility": p.get("eligibilityModule", {}),
                "registry_conditions": p.get("conditionsModule", {}).get("conditions", []),
                "registry_arms": arms,
                "registry_intervention": {"name": name, "description": i.get("description"),
                                          "experimental_arm_labels": experiment},
                "registry_outcomes": p.get("outcomesModule", {}),
                "registry_dates": {
                    k: v for k, v in status.items() if k.endswith("DateStruct")
                },
                "role_requires_review": True,
                **({"registry_background_therapies": background_names} if background_names else {}),
            },
            secondary,
            dm.get("enrollmentInfo", {}).get("count"),
        )
        studies.append(obs)
        # I/II discovery; III/IV data remain in dossiers, not silently counted as early-phase signals.
        if not set(tags) & {"early_I", "I", "II"} or (all_countries and not countries):
            continue
        if status.get("overallStatus") in {"TERMINATED", "SUSPENDED"}:
            published, precision = parse_date(status.get("lastUpdatePostDateStruct", {}).get("date"))
            reason = (status.get("whyStopped") or "").strip()
            stopped = status["overallStatus"] == "TERMINATED"
            if published:
                events.append(EventObservation(
                    str(row.id), candidate, "terminated" if stopped else "suspended",
                    countries[0] if len(countries) == len(all_countries) == 1 else None,
                    None, "unknown", bounds(published, precision)[1],
                    f"{row.external_id}: исследование {'прекращено' if stopped else 'приостановлено'} по записи реестра"
                    f" (запись обновлена {display_date(published, precision)}); "
                    + (f"причина: {reason[:500].rstrip('. ')}" if reason else "причина в записи не указана")
                    + "; фактическая дата остановки неизвестна.",
                    "unknown", row.external_id, "registry", True,
                    quote=reason if reason and reason in row.content else None, aliases=[name, *aliases], phase=phase,
                ))
        updated, updated_precision = parse_date(status.get("lastUpdatePostDateStruct", {}).get("date"))
        for field_name, kind in [
            ("studyFirstPostDateStruct", "protocol_published"),
            ("startDateStruct", "recruitment_started"),
            ("resultsFirstPostDateStruct", "final_results"),
        ]:
            struct = status.get(field_name) or {}
            raw = struct.get("date")
            day, precision = parse_date(raw)
            # An anticipated start is a plan, not an event.
            if kind == "recruitment_started" and struct.get("type") != "ACTUAL":
                continue
            if not day or (
                kind == "final_results"
                and (
                    not row.raw_payload.get("resultsSection")
                    or status.get("overallStatus") != "COMPLETED"
                )
            ):
                continue
            shown = display_date(day, precision)
            summary = {
                "protocol_published": f"{row.external_id}: протокол зарегистрирован в реестре {shown}.",
                "recruitment_started": f"{row.external_id}: набор начат {shown} (фактическая дата по реестру).",
                "final_results": f"{row.external_id}: результаты опубликованы в реестре {shown}; "
                "публикация в реестре не подтверждает клинический успех.",
            }[kind]
            # The start date is a fact about the study, published no earlier than the record version citing it.
            publication = bounds(day, precision)[1]
            if kind == "recruitment_started":
                publication = bounds(updated, updated_precision)[1] if updated else None
                if publication and publication < bounds(day, precision)[0]:
                    publication = None
            for country in (
                countries if len(countries) == 1 and len(all_countries) == 1 else [None]
            ):
                events.append(
                    EventObservation(
                        str(row.id),
                        candidate,
                        kind,
                        country,
                        day,
                        precision,
                        publication,
                        summary,
                        "unknown",
                        row.external_id,
                        "registry",
                        True,
                        aliases=[name, *aliases],
                        phase=phase,
                    )
                )
    return studies, events, notes


def manual_event(record, raw):
    day, precision = parse_date(raw.get("event_date"))
    publication, pp = parse_date(raw.get("publication_date"))
    if (
        raw.get("event_date")
        and day is None
        or raw.get("publication_date")
        and publication is None
    ):
        raise ValueError("Invalid manual dates")
    if raw.get("date_precision", precision) != precision:
        raise ValueError("Manual date precision mismatch")
    kind = raw["kind"]
    country = raw.get("country")
    if kind not in KINDS or country not in {None, "US", "JP", "CN"}:
        raise ValueError("Unknown event kind/country")
    if kind in REGULATORY and country is None:
        raise ValueError("Regulatory event requires jurisdiction")
    if kind in CLINICAL and not raw.get("study_external_id"):
        raise ValueError("Clinical event requires a study identifier")
    quote = raw["quote"]
    if not quote.strip() or quote not in record.content:
        raise ValueError("Manual excerpt must be literal source text")
    if raw.get("signal", "unknown") not in {
        "positive",
        "negative",
        "neutral",
        "unknown",
    }:
        raise ValueError("Invalid signal")
    if (
        raw.get("study_external_id")
        and raw["study_external_id"].casefold() not in record.content.casefold()
    ):
        raise ValueError("Study identifier is absent from source")
    if not any(
        canonical_text(n) in canonical_text(record.content)
        for n in [raw["candidate"], *raw.get("aliases", [])]
        if n.strip()
    ):
        raise ValueError("Candidate name/alias absent from source")
    if (
        not raw["candidate"].strip()
        or raw.get("product_type", "unknown") not in PRODUCT_TYPES
    ):
        raise ValueError("Invalid candidate")
    return EventObservation(
        str(record.id),
        raw["candidate"],
        kind,
        country,
        day,
        precision,
        bounds(publication, pp)[1] if publication else None,
        raw["summary"],
        raw.get("signal", "unknown"),
        raw.get("study_external_id"),
        raw.get("scope", "registry" if kind in CLINICAL else record.external_id),
        True,
        quote,
        list(raw.get("aliases", [])),
        raw.get("product_type", "unknown"),
        raw.get("phase"),
    )


def event_key(e, candidate_id, study_id, disease_id):
    # Scope distinguishes national applications or different protocols; do not merge on name alone.
    return digest(
        [
            str(candidate_id),
            str(study_id) if study_id else None,
            str(disease_id),
            e.kind,
            e.country,
            str(e.date) if e.date else None,
            e.precision,
            e.scope,
        ]
    )


def quality(expected, found):
    """Set-based metrics on a separately reviewed benchmark, not world's recall."""
    exp, got = set(expected), set(found)
    tp, fp, fn = len(exp & got), len(got - exp), len(exp - got)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "missing": sorted(exp - got),
        "unexpected": sorted(got - exp),
    }
