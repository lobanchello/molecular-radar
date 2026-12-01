from datetime import UTC, datetime, time

from pydantic import BaseModel

from radar_ai.core.errors import AIError
from radar_ai.schemas.contracts import Event, Reference, Relevance, Request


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
