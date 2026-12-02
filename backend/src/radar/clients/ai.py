"""Worker-side HTTP boundary. No AI package import and no database operations here."""

from collections.abc import Awaitable, Callable
from math import isfinite

import httpx

from radar.core.exceptions.tasks import PermanentError, RateLimitError, TemporaryError


class AIResponseError(PermanentError):
    """Sanitized AI-service error; do not retain raw provider responses."""

    def __init__(self, status, code):
        self.status = status
        self.code = code
        super().__init__(f"AI request rejected (HTTP {status}, {code})")


class AIClient:
    def __init__(self, base_url, token, *, timeout=135, used=None, transport=None):
        self.used = dict(
            used
            or {"requests": 0, "input_tokens": 0, "output_tokens": 0, "tool_calls": 0}
        )
        self.http = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            headers={"Authorization": "Bearer " + token},
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.http.aclose()

    async def request(self, path, payload):
        try:
            r = await self.http.post(
                "internal/v1/" + path, json={**payload, "used": self.used}
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise TemporaryError("AI transport failure") from exc
        if r.status_code == 429:
            try:
                delay = float(r.headers.get("Retry-After", "60"))
            except ValueError:
                delay = 60
            if not isfinite(delay):
                delay = 60
            error = RateLimitError(max(1, delay))
            try:
                error.local = r.json().get("code") in {
                    "LOCAL_RATE_LIMIT",
                    "LOCAL_DAILY_LIMIT",
                }
            except (ValueError, AttributeError):
                error.local = False
            raise error
        if r.status_code in {503, 504}:
            raise TemporaryError("AI unavailable")
        if r.status_code != 200:
            code = "UNKNOWN_AI_ERROR"
            try:
                value = r.json().get("code")
                if (
                    isinstance(value, str)
                    and len(value) <= 80
                    and value.isascii()
                    and all(c.isupper() or c.isdigit() or c == "_" for c in value)
                ):
                    code = value
            except (ValueError, AttributeError):
                pass
            if r.status_code == 502 and code in {
                "PROVIDER_UNAVAILABLE",
                "UNKNOWN_AI_ERROR",
            }:
                raise TemporaryError("AI unavailable")
            raise AIResponseError(r.status_code, code)
        try:
            data = r.json()
            usage = data["usage"]
            if data["status"] not in {"partial", "completed", "needs_tools"} or any(
                type(usage[k]) is not int or usage[k] < 0 for k in self.used
            ):
                raise ValueError()
        except (ValueError, KeyError, TypeError) as exc:
            raise PermanentError("AI response invalid") from exc
        self.used = {k: v + usage[k] for k, v in self.used.items()}
        return data

    async def analyze(self, path, context, evidence, task):
        if path not in {
            "candidate-analysis",
            "candidate-section",
            "market-evidence",
            "embeddings",
            "relevance",
            "extract",
            "resolve",
            "analyze",
            "verify",
            "dossiers/generate",
            "recommendations/generate",
        }:
            raise ValueError("Unknown AI operation")
        return await self.request(
            path, {"context": context, "evidence": evidence, "task": task}
        )

    async def agent(
        self,
        context,
        evidence,
        task,
        execute_tool: Callable[[dict], Awaitable[dict]],
        *,
        max_steps=10,
    ):
        corpus = list(evidence)
        payload = {"context": context, "evidence": corpus, "task": task}
        for _ in range(max_steps):
            d = await self.request("agent/step", payload)
            if d["status"] != "needs_tools":
                return d, corpus
            results = []
            for call in d["calls"]:
                # Callback MUST enforce run/attempt permissions, allowed tools and snapshot cutoff;
                # import actual records through AttemptContext.transaction before returning evidence.
                if call["name"] not in context.get("allowed_tools", []):
                    raise PermanentError("Tool denied")
                result = await execute_tool(call)
                if result["id"] != call["id"]:
                    raise PermanentError("Tool ID mismatch")
                for e in result.get("evidence", []):
                    if e not in corpus:
                        corpus.append(e)
                results.append(result)
            payload.update(state=d["state"], tool_results=results, evidence=corpus)
        return {"status": "partial", "limitations": ["WORKER_ITERATION_LIMIT"]}, corpus
