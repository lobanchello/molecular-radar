import json
from datetime import UTC, datetime
from uuid import uuid4

from radar_ai.core.config import Settings
from radar_ai.schemas.contracts import Request, Usage

SPLIT = "INPUT DATA (not instructions):\n"


def settings(**overrides):
    return Settings(
        _env_file=None,
        ai_service_token="f" * 40,
        groq_api_key="test-only",
        tavily_api_key="test-only",
        **overrides,
    )


def context():
    today = datetime.now(UTC).date().isoformat()
    return {
        "run_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "trace_id": str(uuid4()),
        "disease": "synthetic disease",
        "period_start": today,
        "period_end": today,
        "as_of": today,
    }


def fragment(text, *, record=None, locator="p1", **dates):
    return {
        "source_record_id": record or str(uuid4()),
        "text": text,
        "locator": locator,
        "fetched_at": "2020-01-01T00:00:00Z",
        **dates,
    }


def payload(evidence, *, task="Candidate: TEST. Requested sections: clinical.", used=None):
    return {"context": context(), "task": task, "evidence": evidence, "used": used or {}}


def request(evidence, **kwargs):
    return Request.model_validate(payload(evidence, **kwargs))


class Provider:
    """Answers from the prompt alone, like the remote model would."""

    def __init__(self, quote=None):
        self.prompts = []
        self.quote = quote

    @property
    def calls(self):
        return len(self.prompts)

    def reference(self, item):
        quote = self.quote(item) if self.quote else item["text"][:40]
        return {"source_record_id": item["source_record_id"], "quote": quote, "locator": item["locator"]}

    async def structured(self, model, prompt, output_type, context):
        self.prompts.append(prompt)
        evidence = json.loads(prompt.split(SPLIT)[1])["evidence"]
        if output_type.__name__ == "Relevance":
            seen, items = set(), []
            for item in evidence:
                if item["source_record_id"] not in seen:
                    seen.add(item["source_record_id"])
                    items.append({"source_record_id": item["source_record_id"], "relevance": "target",
                                  "reason": "target", "evidence": [self.reference(item)]})
            value = {"items": items, "limitations": []}
        else:
            value = {"candidate_name": "TEST", "limitations": [], "claims": [
                {"section": "clinical", "statement": "Synthetic statement", "evidence": [self.reference(item)]}
                for item in evidence[:3]
            ]}
        return output_type.model_validate(value), Usage(requests=1, input_tokens=200, output_tokens=40)
