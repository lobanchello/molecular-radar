"""Structured safety, label and regulator facts carried into a frozen dossier."""

import json
from datetime import date
from urllib.parse import urlsplit

from radar.normalization.identifiers import canonical_text
from radar.pipeline.logic import bounds, parse_date


def posted_results_date(row):
    protocol = row.raw_payload.get("protocolSection") or {}
    status = protocol.get("statusModule") or {}
    posted, precision = parse_date(
        (status.get("resultsFirstPostDateStruct") or {}).get("date")
    )
    return bounds(posted, precision)[1]


def registry_safety(row, study_id, as_of):
    published = posted_results_date(row)
    if not published or published > as_of:
        return []
    module = (row.raw_payload.get("resultsSection") or {}).get(
        "adverseEventsModule"
    ) or {}
    groups = []
    for group in module.get("eventGroups", []):
        if not isinstance(group, dict) or not group.get("title"):
            continue
        for key, label in (
            ("serious", "Серьёзные нежелательные явления"),
            ("other", "Другие нежелательные явления"),
            ("deaths", "Смерти"),
        ):
            affected = group.get(key + "NumAffected")
            at_risk = group.get(key + "NumAtRisk")
            if (
                type(affected) is int
                and type(at_risk) is int
                and 0 <= affected <= at_risk
                and at_risk > 0
            ):
                groups.append(
                    {
                        "study_id": str(study_id),
                        "source_record_id": str(row.id),
                        "url": row.url,
                        "published_date": published.isoformat(),
                        "arm": group["title"],
                        "measure": label,
                        "affected": affected,
                        "at_risk": at_risk,
                        "time_frame": module.get("timeFrame"),
                    }
                )
    return groups


def exact_products(products, names, *, spl=False):
    for product in products:
        if not isinstance(product, dict):
            continue
        if spl:
            ingredient, brand = product.get("ingredient"), product.get("brand")
        else:
            active = product.get("active_ingredients") or []
            if len(active) != 1 or not isinstance(active[0], dict):
                continue
            ingredient, brand = active[0].get("name"), product.get("brand_name")
        if ingredient and any(
            canonical_text(x) in names for x in (ingredient, brand) if x
        ):
            yield product


def application_facts(row, names, as_of):
    data = row.raw_payload
    products = list(exact_products(data.get("products") or [], names))
    if not products or not data.get("application_number"):
        return []
    fact = {
        "authority": "FDA",
        "country": "US",
        "application": data["application_number"],
        "applicant": data.get("sponsor_name"),
        "url": row.url,
        "source_record_id": str(row.id),
        "products": [
            {
                "brand": p.get("brand_name"),
                "form": p.get("dosage_form"),
                "route": p.get("route"),
                "strength": p["active_ingredients"][0].get("strength"),
            }
            for p in products
        ],
    }
    actions = []
    for item in data.get("submissions") or []:
        if not isinstance(item, dict):
            continue
        raw_date = str(item.get("submission_status_date", ""))
        try:
            when = date.fromisoformat(raw_date)
        except ValueError:
            continue
        if when > as_of or not item.get("submission_status"):
            continue
        actions.append(
            {
                "date": when.isoformat(),
                "status": item["submission_status"],
                "type": item.get("submission_type"),
                "number": item.get("submission_number"),
            }
        )
    return [{**fact, "actions": sorted(actions, key=lambda x: x["date"], reverse=True)}]


def label_facts(row, names, as_of):
    data = row.raw_payload
    effective = data.get("effective_date")
    try:
        if date.fromisoformat(effective) > as_of:
            return []
    except (ValueError, TypeError):
        return []
    products = list(exact_products(data.get("products") or [], names, spl=True))
    if not products:
        return []
    # Only use a document-wide dose/mechanism when all normalized products
    # refer to the same active ingredient. Retain the package link per NDC.
    whole_label = len({canonical_text(p["ingredient"]) for p in products}) == 1 and len(
        products
    ) == len(data["products"])
    publication = getattr(row, "published_at", None)
    if publication and publication.date() > as_of:
        return []
    ref = {
        "country": "US",
        "date": publication.date().isoformat() if publication else effective,
        "effective_date": effective,
        "url": row.url,
        "title": row.title,
        "source_record_id": str(row.id),
    }
    observations = []
    for product in products:
        excerpt = json.dumps(product, ensure_ascii=False, sort_keys=True)
        if excerpt not in row.content:
            continue
        for package in product.get("packages", []):
            observations.append(
                {
                    "key": "package_amount",
                    "value": package["total_active"],
                    "unit": product["unit"],
                    "scope": f"{product['brand']}, {product['form']}, NDC {package['ndc']}",
                    "denominator": "одна упаковка",
                    "origin": "derived",
                    **ref,
                    "evidence": [{"source_record_id": str(row.id), "quote": excerpt}],
                }
            )
    if whole_label:
        observations.extend(
            {
                "key": "daily_dose",
                **dose,
                "unit": dose["unit"] + "/day",
                "denominator": "один день",
                "origin": "derived",
                **ref,
                "evidence": [{"source_record_id": str(row.id), "quote": dose["quote"]}],
            }
            for dose in data.get("adult_daily_doses", [])
            if dose["quote"] in row.content
        )
    for observation in observations:
        observation.update(observation_scope="candidate", review_status="unverified")
    sections = (data.get("sections") or {}) if whole_label else {}
    return [
        {
            **ref,
            "products": products,
            "indications": sections.get("indications", []),
            "mechanism": sections.get("mechanism", []),
            "observations": observations,
        }
    ]


def candidate_facts(candidate, rows, as_of):
    names = {
        canonical_text(candidate["name"]),
        *(canonical_text(a["alias"]) for a in candidate.get("aliases", [])),
    }
    applications, labels = [], []
    for row in rows:
        data = row.raw_payload
        if not isinstance(data, dict):
            continue
        host = urlsplit(row.url or "").hostname
        if host == "www.accessdata.fda.gov" and data.get("application_number"):
            applications.extend(application_facts(row, names, as_of))
        elif host == "dailymed.nlm.nih.gov" and data.get("format") == "dailymed_spl":
            labels.extend(label_facts(row, names, as_of))
    return {"applications": applications, "labels": labels}
