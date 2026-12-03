"""Bounded retrieval over this run's authorized immutable source records.

Lexical shortlist + multilingual embeddings + pgvector cosine ranking. Never
search the global corpus by text or vector without an explicit authorized set.
"""
import json
import logging
import math
import re
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from radar.clients.ai_tools import evidence_fragment
from radar.core.exceptions.tasks import PermanentError, RateLimitError, TemporaryError
from radar.normalization.identifiers import candidate_pattern
from radar.pipeline.logic import canonical_text, disease_match
from radar.pipeline.source_policy import REGIONAL_DOMAINS, domain_matches

log = logging.getLogger(__name__)
CHUNK = 1400
STRIDE = 1100
SHORTLIST = 6
FINAL = 3

KEYWORDS = {
    "clinical": ("endpoint", "efficacy", "results", "randomized", "placebo", "cohort", "результат", "эффективност", "有効性", "疗效"),
    "safety": ("safety", "adverse", "tolerability", "serious", "нежелательн", "безопасност", "安全性", "副作用"),
    "regulatory": ("approval", "approved", "regulator", "application", "label", "submission_status", "submission_status_date", "indications and usage", "регистрац", "показани", "承認", "批准"),
    "patents": ("patent", "patent application", "expiry", "intellectual property", "патент", "изобретен", "特許", "专利"),
    "technology": ("manufactur", "formulation", "synthesis", "production", "производств", "синтез", "製造", "生产"),
    "alternatives": ("standard of care", "comparator", "guideline", "treatment", "dose", "replacement", "рекомендац", "терапи", "лекарствен", "назнача", "лечени", "дозиров", "препарат", "заместительн"),
    "demand": ("prevalence", "incidence", "population", "price", "procurement", "пациент", "распростран", "закупк", "цена", "заболеваем"),
    "market_economics": ("price", "procurement", "cost", "pack size", "reimbursement", "daily dose", "mg/day", "цена", "стоимост", "закупк", "упаков", "суточная доз", "руб.", "рублей", "рубл", "мг/сут"),
    "disease_economics": ("prevalence", "incidence", "epidemiolog", "patient registry", "распростран", "заболеваем", "численност", "регистр пациент", "зарегистрировано пациент", "на 100", "на 10", "закупк", "стоимост", "цена"),
    "dose_economics": ("daily dose", "once daily", "twice daily", "mg/day", "recommended dose", "dosage", "tablet", "capsule", "pack size", "package contains", "how supplied", "bottles of", "суточная доз", "упаков", "мг/сут"),
}


def host_for(row):
    return (urlsplit(getattr(row, "url", "") or "").hostname or "").lower()


def authority(row, sections):
    host = host_for(row)
    if "regulatory" in sections:
        if any(domain_matches(host, d) for d in ("fda.gov", "pmda.go.jp", "mhlw.go.jp", "nmpa.gov.cn", "cde.org.cn", "grls.rosminzdrav.ru", "dailymed.nlm.nih.gov")):
            return 35
        if domain_matches(host, "clinicaltrials.gov"):
            return 0
    if set(sections) & {"dose_economics", "market_economics"} and any(
        domain_matches(host, d) for d in ("fda.gov", "dailymed.nlm.nih.gov", "pmda.go.jp", "grls.rosminzdrav.ru", "zakupki.gov.ru")
    ):
        return 24
    if "alternatives" in sections and any(domain_matches(host, d) for d in ("cr.minzdrav.gov.ru", "endojournals.ru", "endocrincentr.ru")):
        return 20
    if any(domain_matches(host, d) for d in (
        "clinicaltrials.gov", "fda.gov", "pmda.go.jp", "mhlw.go.jp",
        "nmpa.gov.cn", "cde.org.cn", "grls.rosminzdrav.ru", "cr.minzdrav.gov.ru",
        "rosstat.gov.ru", "zakupki.gov.ru", "fips.ru", "rospatent.gov.ru", "eapo.org",
    )):
        return 9
    if any(domain_matches(host, d) for domains in REGIONAL_DOMAINS.values() for d in domains):
        return 5
    return 0


def structured_outcomes(row, sections):
    """Select exact spans of the registry's original result objects, not generated summaries."""
    payload = getattr(row, "raw_payload", None)
    if not isinstance(payload, dict) or not payload.get("protocolSection"):
        return []
    results = payload.get("resultsSection") or {}
    candidates = []
    if "clinical" in sections:
        measures = (results.get("outcomeMeasuresModule") or {}).get("outcomeMeasures", [])
        for item in measures:
            if not isinstance(item, dict) or not item.get("classes"):
                continue
            candidates.append((35 if item.get("type") == "PRIMARY" else 23, item))
    if "safety" in sections and results.get("adverseEventsModule"):
        candidates.append((31, results["adverseEventsModule"]))
    spans = []
    for score, obj in candidates:
        encoded = json.dumps(obj, ensure_ascii=False, sort_keys=True)
        at = row.content.find(encoded)
        if at < 0:
            continue
        if len(encoded) <= CHUNK:
            spans.append((score, at, len(encoded)))
        else:
            # Preserve exact offsets. A long result table can need two distinct spans:
            # one with numerical observations and one with title, units and follow-up.
            marker = encoded.find('"measurements"')
            if marker < 0:
                marker = encoded.find('"seriousEvents"')
            offset = max(0, marker - 200)
            spans.append((score, at + offset, min(CHUNK, len(encoded) - offset)))
            spans.append((score - 1, at + len(encoded) - CHUNK, CHUNK))
    return spans



def document_windows(text):
    """Prefer paragraph and row boundaries while preserving overlapping context."""
    start = 0
    while start < len(text):
        end = min(start + CHUNK, len(text))
        if end < len(text):
            paragraph = text.rfind("\n", start + STRIDE, end)
            if paragraph >= 0:
                end = paragraph + 1
        yield start, end
        if end == len(text):
            break
        overlap = end - (CHUNK - STRIDE)
        paragraph = text.rfind("\n", max(start + 1, overlap - 150), overlap)
        start = paragraph + 1 if paragraph >= 0 else overlap

def lexical_shortlist(job, rows, molecules, sections, *, limit=SHORTLIST):
    name = canonical_text(job["name"])
    terms = {job["name"].casefold()}
    for molecule in molecules:
        if name in {canonical_text(molecule["name"]), *(canonical_text(a) for a in molecule.get("aliases", []) if a)}:
            terms.update(a.casefold() for a in [molecule["name"], *molecule.get("aliases", [])] if a)
    terms.update(a.casefold() for a in job.get("aliases", []) if a)
    candidate = candidate_pattern(terms)
    dictionary = job.get("disease_scope")
    keywords = tuple(k for section in sections for k in KEYWORDS.get(section, ()))
    preferred = set(job.get("records", [])) | set(job.get("extra", []))
    attributable = set(job.get("records", []))
    scored = []
    structured_keys = {"clinical": set(), "safety": set()}
    for row in rows:
        folded = row.content.casefold()
        identity = disease_match([row.content], dictionary) if dictionary else bool(candidate.search(folded))
        if dictionary and not identity:
            continue
        if not identity and str(row.id) not in attributable:
            continue
        if set(sections) <= {"patents", "technology"}:
            # A clinical protocol's copyright or trial claim is not a patent or production disclosure.
            legal = re.search(r"\b(?:US|RU|EP|WO|JP|CN|EA)\s*\d{5,}[A-Z0-9]*\b", row.content, re.I)
            explicit = any(x in folded for x in ("patent application", "patent protection", "patent rights", "патент", "特許", "专利", "manufacturing process", "chemical synthesis", "производственный процесс"))
            if not legal and not explicit:
                continue
        rank = authority(row, sections)
        # Registry protocols are not regulatory decisions. FDA application objects
        # use terse submission_status codes rather than the word "approved".
        payload = getattr(row, "raw_payload", None)
        if sections == ("regulatory",) and isinstance(payload, dict) and payload.get("protocolSection"):
            continue
        if "regulatory" in sections and domain_matches(host_for(row), "fda.gov") and isinstance(payload, dict):
            for key in ("submissions", "products", "openfda"):
                obj = payload.get(key)
                if not obj:
                    continue
                entries = obj if isinstance(obj, list) else [obj]
                for item in entries[:12]:
                    encoded = json.dumps(item, ensure_ascii=False, sort_keys=True)
                    at = row.content.find(encoded)
                    if at >= 0:
                        size = min(CHUNK, len(encoded))
                        # Prioritize the actual disposition and date over marketing metadata.
                        weight = 42 if key == "submissions" and isinstance(item, dict) and item.get("submission_status") == "AP" else 25
                        scored.append((rank + weight, str(row.id), at, size, row))
        if str(row.id) in attributable:
            for section in ("clinical", "safety"):
                if section not in sections:
                    continue
                for score, at, size in structured_outcomes(row, (section,)):
                    scored.append((score + rank, str(row.id), at, size, row))
                    structured_keys[section].add((str(row.id), at, size))
        chunks = []
        for start, end in document_windows(row.content):
            fragment = row.content[start:end]
            if not fragment.strip():
                continue
            value = fragment.casefold()
            mentions = bool(candidate.search(value))
            matches = sum(k in value for k in keywords)
            if not matches:
                continue
            if set(sections) & {"demand", "market_economics", "disease_economics", "dose_economics"} and not re.search(r"\d", value):
                continue
            score = rank + 4 * bool(mentions) + 2 * matches + bool(str(row.id) in preferred)
            chunks.append((score, start, end - start))
        for score, at, size in sorted(chunks, key=lambda x: (-x[0], x[1]))[:2]:
            scored.append((score, str(row.id), at, size, row))
    ranked = sorted(scored, key=lambda x: (-x[0], x[1], x[2]))
    first, rest, seen, spans = [], [], set(), set()
    for entry in ranked:
        span = entry[1:4]
        if span in spans:
            continue
        spans.add(span)
        if entry[1] in seen:
            rest.append(entry)
        else:
            first.append(entry)
            seen.add(entry[1])
    # Never let a weak protocol displace an actual posted result solely for diversity.
    chosen = first + rest
    if set(sections) & {"clinical", "safety"}:
        structured = [e for e in ranked if any(e[1:4] in keys for keys in structured_keys.values())]
        # Reserve one published clinical result and one safety observation if both
        # exist. Multiple primary endpoints must not crowd out adverse events.
        reserved = [
            entry for section in ("clinical", "safety")
            if (entry := next((e for e in ranked if e[1:4] in structured_keys[section]), None)) is not None
        ]
        selected = []
        for entry in [*reserved, *structured[:2], *chosen]:
            if entry[1:4] not in [x[1:4] for x in selected]:
                selected.append(entry)
        chosen = selected
    return [evidence_fragment(row, start=at, size=size)
            for _, _, at, size, row in chosen[:limit]]


def key_for(fragment):
    match = re.fullmatch(r"content\[(\d+):(\d+)\]", fragment["locator"])
    if not match:
        raise ValueError("Invalid fragment locator")
    return fragment["source_record_id"], int(match[1]), int(match[2])


def vector_literal(vector):
    if len(vector) != 1024 or any(type(v) not in (int, float) or not math.isfinite(v) for v in vector):
        raise ValueError("Invalid vector")
    if not any(vector):
        raise ValueError("Zero vector")
    return json.dumps(vector, separators=(",", ":"), allow_nan=False)


KEYS = """WITH selected AS (
    SELECT * FROM jsonb_to_recordset(CAST(:keys AS jsonb))
        AS k(source_record_id uuid, start_offset integer, end_offset integer)
)"""


def key_params(fragments):
    return json.dumps([
        dict(zip(("source_record_id", "start_offset", "end_offset"), key_for(f)))
        for f in fragments
    ])


async def retrieve_corpus(attempt, ai, context, job, rows, molecules, sections):
    from radar.core.config import settings

    fragments = lexical_shortlist(job, rows, molecules, sections)
    if not fragments or not settings.pipeline_rag_enabled:
        return fragments[:FINAL], "lexical", None
    model = settings.pipeline_embedding_model
    params = {"keys": key_params(fragments), "model": model}
    try:
        async with attempt.transaction() as session:
            existing = (await session.execute(text(KEYS + """
                SELECT e.source_record_id, e.start_offset, e.end_offset
                FROM evidence_chunks e JOIN selected k USING (source_record_id, start_offset, end_offset)
                WHERE e.model = :model
            """), params)).all()
        cached = {(str(row[0]), row[1], row[2]) for row in existing}
        missing = [f for f in fragments if key_for(f) not in cached]
        # At most six new fragments plus one query in a single bounded request.
        answer = await ai.analyze(
            "embeddings", context, missing,
            f"{context['disease']} {job['name']} {', '.join(sections)}"[:500],
        )
        vectors = (answer.get("result") or {}).get("vectors")
        if answer.get("model") != model or not isinstance(vectors, list) or len(vectors) != len(missing) + 1:
            raise ValueError("Embedding response mismatch")
        query_vector = vector_literal(vectors[0])
        async with attempt.transaction() as session:
            for fragment, vector in zip(missing, vectors[1:]):
                rid, start, end = key_for(fragment)
                await session.execute(text("""
                    INSERT INTO evidence_chunks
                    (source_record_id, start_offset, end_offset, model, embedding)
                    VALUES (CAST(:rid AS uuid), :start, :end, :model, CAST(:vector AS vector))
                    ON CONFLICT DO NOTHING
                """), {"rid": rid, "start": start, "end": end, "model": model,
                       "vector": vector_literal(vector)})
            ranked = (await session.execute(text(KEYS + """
                SELECT e.source_record_id, e.start_offset, e.end_offset
                FROM evidence_chunks e JOIN selected k USING (source_record_id, start_offset, end_offset)
                WHERE e.model = :model
                ORDER BY e.embedding <=> CAST(:query AS vector),
                         e.source_record_id, e.start_offset
            """), {**params, "query": query_vector})).all()
        vector_rank = {(str(r[0]), r[1], r[2]): i for i, r in enumerate(ranked)}
        # Reciprocal rank fusion, only over exact authorized shortlist keys.
        order = sorted(enumerate(fragments), key=lambda x: (
            -(1 / (10 + x[0]) + 1 / (10 + vector_rank.get(key_for(x[1]), 20))), x[0]
        ))
        # The lexical stage reserves published outcome/safety spans first.
        # Keep these two slots for joint analysis even after vector reranking.
        if {"clinical", "safety"} <= set(sections):
            order = [(i, f) for i, f in enumerate(fragments[:2])] + [
                (i, f) for i, f in order if i >= 2
            ]
        return [f for _, f in order[:FINAL]], "hybrid", {
            "role": "embedding", "candidate": job["name"], "sections": list(sections),
            "response": {k: v for k, v in answer.items() if k != "result"},
        }
    except (SQLAlchemyError, ValueError, PermanentError, RateLimitError, TemporaryError) as exc:
        # Keep the independent analyst stage usable if the optional embedding endpoint
        # fails. DurableAIClient has already recorded a dispatched request if applicable.
        log.warning("retrieval_fallback type=%s", type(exc).__name__)
        return fragments[:FINAL], "lexical_fallback", None

def normalized_result_hints(job, rows, corpus, *, limit=220):
    """Guide the model using the same normalized result parser as the frozen dossier.
    Hints never replace quotations and are restricted to results in supplied evidence.
    """
    from radar.pipeline.persistence import raw_results

    texts = {}
    for fragment in corpus:
        texts.setdefault(fragment["source_record_id"], []).append(fragment["text"])
    hints = []
    for row in rows:
        rid = str(row.id)
        if rid not in texts or rid not in set(job.get("records", [])):
            continue
        try:
            observations = raw_results(row, row.id, row.id)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        for observation in observations:
            if observation.value is None or observation.endpoint_type != "primary":
                continue
            measurement = observation.statistics.get("measurement") or {}
            token = str(measurement.get("value", ""))
            if not token or not any(json.dumps(token, ensure_ascii=False) in part for part in texts[rid]):
                continue
            hint = f"{row.external_id}: {observation.endpoint}, {observation.arm}, {token} {observation.unit or ''}, {observation.followup or ''}"
            if len(hint) <= limit and hint not in hints:
                hints.append(hint)
            if len("; ".join(hints)) >= limit:
                break
    return "; ".join(hints)[:limit]
