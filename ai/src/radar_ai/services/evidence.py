import logging
from datetime import UTC, datetime, time

from pydantic import BaseModel

from radar_ai.core.errors import AIError
from radar_ai.schemas.contracts import CandidateSection, Event, MarketEvidence, Recommendation, Reference, Relevance, Request


log = logging.getLogger(__name__)


def check_input(req: Request):
    cutoff = datetime.combine(req.context.as_of, time.max, tzinfo=UTC)
    if req.context.as_of > datetime.now(UTC).date():
        raise AIError("FUTURE_SNAPSHOT")
    seen = {}
    for e in req.evidence:
        if any(x and x > cutoff for x in (e.fetched_at, e.published_at, e.updated_at)):
            raise AIError("EVIDENCE_AFTER_SNAPSHOT")
        key = (e.source_record_id, e.locator)
        if key in seen and seen[key] != e:
            raise AIError("CONFLICTING_EVIDENCE")
        seen[key] = e
    return seen


def verify_output(output, req):
    records = check_input(req)

    def walk(v):
        if isinstance(v, Reference):
            record = records.get((v.source_record_id, v.locator))
            if record is None or not v.quote.strip() or v.quote not in record.text:
                raise AIError("UNGROUNDED_OUTPUT", 502)
        elif isinstance(v, BaseModel):
            if isinstance(v, Event):
                if any(
                    d and d > req.context.as_of
                    for d in (v.event_date, v.publication_date)
                ):
                    raise AIError("FUTURE_EVENT", 502)
            for k in type(v).model_fields:
                walk(getattr(v, k))
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)

    walk(output)
    if isinstance(output, Relevance):
        expected = {e.source_record_id for e in req.evidence}
        ids = [i.source_record_id for i in output.items]
        if (
            set(ids) != expected
            or len(ids) != len(set(ids))
            or any(
                any(r.source_record_id != i.source_record_id for r in i.evidence)
                for i in output.items
            )
        ):
            raise AIError("INCOMPLETE_RELEVANCE", 502)
    return output

def filter_grounded(output, req):
    """Keep independent grounded items; never weaken exact quotation validation."""
    records = check_input(req)
    field = ("claims" if isinstance(output, CandidateSection) else
             "observations" if isinstance(output, MarketEvidence) else
             "rationale" if isinstance(output, Recommendation) else None)
    if field is None:
        return verify_output(output, req), 0
    values = getattr(output, field)
    kept = []
    for index, value in enumerate(values, 1):
        # Repair only a wrong locator when the exact original quote occurs in
        # exactly one supplied fragment of the SAME record. Never change UUID or quote.
        if isinstance(output, (CandidateSection, MarketEvidence)):
            corrected = []
            for ref in value.evidence:
                original = records.get((ref.source_record_id, ref.locator))
                if original is not None and ref.quote.strip() and ref.quote in original.text:
                    corrected.append(ref)
                    continue
                matches = [e for (rid, _), e in records.items()
                           if rid == ref.source_record_id and ref.quote.strip() and ref.quote in e.text]
                corrected.append(ref.model_copy(update={"locator": matches[0].locator}) if len(matches) == 1 else ref)
            value = value.model_copy(update={"evidence": corrected})
        try:
            verify_output(value, req)
        except AIError as exc:
            if exc.code != "UNGROUNDED_OUTPUT":
                raise
            reasons = []
            for ref in value.evidence:
                record = records.get((ref.source_record_id, ref.locator))
                if record is None:
                    reasons.append("locator_not_in_packet")
                elif not ref.quote.strip():
                    reasons.append("empty_quote")
                elif ref.quote not in record.text:
                    reasons.append("quote_not_in_fragment")
            log.info("evidence_rejected field=%s item=%d reasons=%s", field, index, reasons)
        else:
            kept.append(value)
    changes = {field: kept}
    # A rejected rationale cannot support an investment action.
    if isinstance(output, Recommendation) and (not kept or len(kept) != len(values)):
        changes["proposed_action"] = None
    return output.model_copy(update=changes), len(values) - len(kept)
