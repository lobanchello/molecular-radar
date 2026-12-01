"""Typed intermediate evidence; domain IDs are assigned in a later pipeline stage."""

import json
from hashlib import sha256

from pydantic import Field, JsonValue

from radar.adapters.errors import SourceProtocolError
from radar.adapters.schemas import DTO, RawSourceRecord

PHASE = {
    "EARLY_PHASE1": "early_I",
    "PHASE1": "I",
    "PHASE2": "II",
    "PHASE3": "III",
    "PHASE4": "IV",
    "NA": "NA",
}


class InterventionObservation(DTO):
    name: str
    raw_type: str | None = None
    arm_labels: tuple[str, ...] = ()
    other_names: tuple[str, ...] = ()
    role: str = "unknown"
    is_placebo: bool = False
    description: str | None = None


class EndpointObservation(DTO):
    key: str
    name: str
    type: str
    time_frame: str | None = None
    description: str | None = None


class StudyObservation(DTO):
    external_id: str
    source_key: str = "clinicaltrials"
    title: str | None = None
    sponsor: str | None = None
    protocol_number: str | None = None
    secondary_identifiers: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    phase_raw: tuple[str, ...] = ()
    phase_tags: tuple[str, ...] = ()
    status: str | None = None
    stop_reason: str | None = None
    countries_raw: tuple[str, ...] = ()
    site_statuses: tuple[dict[str, JsonValue], ...] = ()
    eligibility: dict[str, JsonValue] = Field(default_factory=dict)
    study_type: str | None = None
    design: dict[str, JsonValue] = Field(default_factory=dict)
    dates: dict[str, JsonValue] = Field(default_factory=dict)
    arms: tuple[dict[str, JsonValue], ...] = ()
    interventions: tuple[InterventionObservation, ...] = ()
    endpoints: tuple[EndpointObservation, ...] = ()
    results: dict[str, JsonValue] | None = None


def normalize_study(record: RawSourceRecord):
    if record.source_key != "clinicaltrials" or not isinstance(
        record.raw_payload, dict
    ):
        raise SourceProtocolError("Wrong clinical study record type")
    p = record.raw_payload["protocolSection"]
    i = p["identificationModule"]
    if i["nctId"] != record.external_id:
        raise SourceProtocolError("Study identity mismatch")
    s = p.get("statusModule", {})
    d = p.get("designModule", {})
    a = p.get("armsInterventionsModule", {})
    arms = tuple(a.get("armGroups", []))
    arm_types = {x.get("label"): x.get("type") for x in arms}
    interventions = []
    for item in a.get("interventions", []):
        labels = tuple(item.get("armGroupLabels", []))
        types = {arm_types.get(label) for label in labels}
        name = item["name"]
        placebo = item.get("type") == "PLACEBO" or name.strip().casefold() == "placebo"
        # Shared arms and background therapy must not become investigational candidates.
        # Even an experimental arm can contain standard of care; only explicit comparator
        # arms are labeled automatically. Investigational/background require evidence review.
        role = (
            "comparator"
            if placebo
            or (
                types
                and types
                <= {"ACTIVE_COMPARATOR", "PLACEBO_COMPARATOR", "SHAM_COMPARATOR"}
            )
            else "unknown"
        )
        interventions.append(
            InterventionObservation(
                name=name,
                raw_type=item.get("type"),
                arm_labels=labels,
                other_names=tuple(item.get("otherNames", [])),
                role=role,
                is_placebo=placebo,
                description=item.get("description"),
            )
        )
    endpoints = []
    seen_keys = {}
    outcomes = p.get("outcomesModule", {})
    for kind, field in [
        ("primary", "primaryOutcomes"),
        ("secondary", "secondaryOutcomes"),
        ("other", "otherOutcomes"),
    ]:
        for item in outcomes.get(field, []):
            canonical = json.dumps(
                [kind, item["measure"], item.get("timeFrame"), item.get("description")],
                ensure_ascii=False,
            )
            fingerprint = sha256(canonical.encode()).hexdigest()[:20]
            seen_keys[fingerprint] = seen_keys.get(fingerprint, 0) + 1
            endpoints.append(
                EndpointObservation(
                    key=f"{kind}:{fingerprint}:{seen_keys[fingerprint]}",
                    name=item["measure"],
                    type=kind,
                    time_frame=item.get("timeFrame"),
                    description=item.get("description"),
                )
            )
    sites = p.get("contactsLocationsModule", {}).get("locations", [])
    phases = tuple(d.get("phases", []))
    return StudyObservation(
        external_id=record.external_id,
        title=record.title,
        sponsor=p.get("sponsorCollaboratorsModule", {})
        .get("leadSponsor", {})
        .get("name"),
        protocol_number=i.get("orgStudyIdInfo", {}).get("id"),
        secondary_identifiers=tuple(
            x["id"] for x in i.get("secondaryIdInfos", []) if x.get("id")
        ),
        conditions=tuple(p.get("conditionsModule", {}).get("conditions", [])),
        phase_raw=phases,
        phase_tags=tuple(PHASE[x] for x in phases if x in PHASE),
        status=s.get("overallStatus"),
        stop_reason=s.get("whyStopped"),
        countries_raw=tuple(sorted({x["country"] for x in sites if x.get("country")})),
        site_statuses=tuple(
            {k: x[k] for k in ("facility", "city", "country", "status") if k in x}
            for x in sites
        ),
        eligibility=p.get("eligibilityModule", {}),
        study_type=d.get("studyType"),
        design=d,
        dates={k: v for k, v in s.items() if k.endswith("DateStruct")},
        arms=arms,
        interventions=tuple(interventions),
        endpoints=tuple(endpoints),
        results=record.raw_payload.get("resultsSection"),
    )
