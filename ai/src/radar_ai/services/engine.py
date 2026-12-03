import asyncio
import hashlib
import json
import logging
import time
from collections import OrderedDict

from prometheus_client import Counter, Histogram

from radar_ai.core.budget import BudgetManager
from radar_ai.core.errors import AIError
from radar_ai.core.security import decode_state, encode_state
from radar_ai.prompts.manager import SYSTEM, VERSION, prompt_for
from radar_ai.schemas.contracts import OUTPUTS, Reply, ToolCall, Usage
from radar_ai.services.evidence import check_input, filter_grounded
from radar_ai.tools.definitions import validate_call

CALLS = Counter("radar_ai_calls_total", "LLM calls", ["model", "outcome"])
TOKENS = Counter(
    "radar_ai_tokens_total", "Reported token usage", ["model", "direction"]
)
LATENCY = Histogram("radar_ai_call_seconds", "LLM latency", ["model"])
log = logging.getLogger("radar_ai")


def evidence_digest(req):
    return sorted(
        {hashlib.sha256(e.model_dump_json().encode()).hexdigest() for e in req.evidence}
    )


class Engine:
    def __init__(self, settings, provider):
        self.s = settings
        self.provider = provider
        self.budget = BudgetManager(settings)
        self.sem = asyncio.Semaphore(settings.ai_concurrency)
        # Only public URL leads, never documents, user data or model conclusions.
        self.search_cache = OrderedDict()

    def reply(self, model, usage, **kwargs):
        return Reply(model=model, prompt_version=VERSION, usage=usage, **kwargs)

    async def invoke(self, model, req, prompt, method, *args, overhead=0):
        check_input(req)
        if len(prompt.encode()) > self.s.ai_max_context_bytes:
            raise AIError("CONTEXT_TOO_LARGE", 422)
        estimate = self.budget.estimate(prompt + SYSTEM, overhead)
        self.budget.check_run(req.used, estimate)
        async with self.sem:
            models = [model, self.s.ai_primary_model, self.s.ai_complex_model, self.s.ai_fast_model]
            model, reservation = await self.budget.reserve_any(models, estimate)
            try:
                with LATENCY.labels(model).time():
                    result = await method(model, prompt, *args)
                usage = result[-1]
                await self.budget.reconcile(reservation, usage.tokens)
                CALLS.labels(model, "ok").inc()
                TOKENS.labels(model, "input").inc(usage.input_tokens)
                TOKENS.labels(model, "output").inc(usage.output_tokens)
                log.info(
                    "llm_completed run_id=%s attempt_id=%s trace_id=%s model=%s prompt_version=%s input_tokens=%d output_tokens=%d",
                    req.context.run_id,
                    req.context.attempt_id,
                    req.context.trace_id,
                    model,
                    VERSION,
                    usage.input_tokens,
                    usage.output_tokens,
                )
                return (*result, model)
            except AIError as exc:
                CALLS.labels(model, "error").inc()
                log.warning("llm_failed model=%s code=%s status=%s retry_after=%s",
                            model, exc.code, exc.status, exc.retry_after)
                if exc.status == 429:
                    await self.budget.block(model, exc.retry_after or 60)
                    # Retry may use another compatible model, never the blocked one.
                    delay = await self.budget.next_available_delay(models, estimate)
                    raise AIError(exc.code, 429, delay) from None
                if exc.code == "MODEL_OUTPUT_INVALID":
                    # The next bounded worker retry can select a different eligible model.
                    # Retain this reservation: the failed provider usage is unknown.
                    await self.budget.block(model, 20)
                raise
            except Exception:
                CALLS.labels(model, "error").inc()
                raise

    async def research(self, req):
        from datetime import UTC, datetime

        if req.context.replay or req.context.as_of != datetime.now(UTC).date():
            raise AIError("LIVE_SEARCH_DENIED", 422)
        model = getattr(self.provider, "research_model", self.s.ai_fast_model)
        if req.mode and model.startswith("tavily:"):
            model = "tavily:" + req.mode
        prompt = (
            "Find primary public documents for the following research task. "
            "Use the supplied domain allowlist for targeted search. Prefer official and primary sources. "
            "Return up to twelve cited HTTPS document URLs. Never invent a URL. "
            "Search results are leads, not verified evidence.\nINPUT DATA:\n"
            + json.dumps(
                {
                    "domains": req.domains,
                    "task": req.task,
                    "disease": req.context.disease,
                    "countries": req.context.countries,
                    "period_start": str(req.context.period_start),
                    "period_end": str(req.context.period_end),
                },
                ensure_ascii=False,
            )
        )
        is_search = model.startswith("tavily:")
        planned = model == "tavily:agent"
        estimate = 1 if model == "tavily:search" else max(2000, self.budget.estimate(prompt, 300))
        if req.used.tool_calls + 1 > self.s.ai_max_tool_calls:
            raise AIError("RUN_BUDGET_EXHAUSTED", 422)
        self.budget.check_run(req.used, estimate, requests=2 if planned else 1)
        cache_key = hashlib.sha256((str(req.context.as_of) + "\n" + prompt).encode()).hexdigest()
        async with self.sem:
            # Cache only identical deterministic searches on the same UTC date.
            cached = self.search_cache.get(cache_key) if model == "tavily:search" else None
            if cached and time.monotonic() - cached[0] < 1800:
                self.search_cache.move_to_end(cache_key)
                log.info("search_cache_hit run_id=%s", req.context.run_id)
                return self.reply(model, Usage(), status="completed", result={"urls": list(cached[1])})
            if is_search:
                await self.budget.reserve_search()
            reservation = await self.budget.reserve(self.s.ai_fast_model if planned else model, estimate)
            try:
                urls, usage = await self.provider.research(model, prompt)
                await self.budget.reconcile(reservation, usage.tokens)
                if model == "tavily:search" and urls:
                    self.search_cache[cache_key] = (time.monotonic(), tuple(urls))
                    self.search_cache.move_to_end(cache_key)
                    while len(self.search_cache) > 128:
                        self.search_cache.popitem(last=False)
                CALLS.labels(model, "ok").inc()
                TOKENS.labels(model, "input").inc(usage.input_tokens)
                TOKENS.labels(model, "output").inc(usage.output_tokens)
            except Exception:
                CALLS.labels(model, "error").inc()
                raise
        limitations = [] if urls else ["NO_SEARCH_LEADS"]
        if (req.used.plus(usage).tokens > self.s.ai_max_tokens_per_run
                or req.used.plus(usage).tool_calls > self.s.ai_max_tool_calls):
            limitations.append("RUN_BUDGET_EXHAUSTED")
        return self.reply(
            model,
            usage,
            status="partial" if limitations else "completed",
            result={"urls": urls},
            limitations=limitations,
        )

    async def embeddings(self, req):
        check_input(req)
        model = self.s.ai_embedding_model
        if not self.s.ai_embeddings_enabled:
            raise AIError("LOCAL_EMBEDDINGS_DISABLED", 422)
        texts = [req.task, *[item.text for item in req.evidence]]
        estimate = 1
        self.budget.check_run(req.used, estimate)
        if len("".join(texts).encode()) > self.s.ai_max_context_bytes:
            raise AIError("CONTEXT_TOO_LARGE", 422)
        async with self.sem:
            reservation = await self.budget.reserve(model, estimate)
            try:
                vectors, usage = await self.provider.embeddings(model, texts)
                await self.budget.reconcile(reservation, usage.tokens)
                CALLS.labels(model, "ok").inc()
                TOKENS.labels(model, "input").inc(usage.input_tokens)
            except Exception:
                CALLS.labels(model, "error").inc()
                raise
        return self.reply(model, usage, status="completed", result={"vectors": vectors})

    async def structured(self, op, req):
        model = (
            self.s.ai_fast_model
            if op in {"relevance", "extract", "market_evidence"}
            else (self.s.ai_complex_model or self.s.ai_primary_model)
            if op == "recommendations" or (op == "candidate_section" and any(term in req.task.lower() for term in ("sections: patents", "sections: demand")))
            else self.s.ai_primary_model
        )
        check_input(req)
        if not req.evidence:
            return self.reply(
                model, Usage(), status="partial", limitations=["NO_EVIDENCE"]
            )
        schema = OUTPUTS[op]
        prompt = prompt_for(op, req)
        try:
            output, usage, model = await self.invoke(
                model,
                req,
                prompt,
                self.provider.structured,
                schema,
                req.context,
                overhead=len(json.dumps(schema.model_json_schema())) // 3,
            )
        except AIError as exc:
            if exc.code in {
                "RUN_BUDGET_EXHAUSTED",
                "CONTEXT_TOO_LARGE",
                "CONTEXT_BUDGET_EXCEEDED",
            }:
                return self.reply(
                    model, Usage(), status="partial", limitations=[exc.code]
                )
            raise
        try:
            output, dropped = filter_grounded(output, req)
        except AIError as exc:
            return self.reply(model, usage, status="partial", limitations=[exc.code])
        limits = list(output.limitations)
        if dropped:
            limits.append(f"UNGROUNDED_ITEMS_DROPPED:{dropped}")
            log.info("evidence_items_dropped model=%s operation=%s count=%d", model, op, dropped)
        if req.used.plus(usage).tokens > self.s.ai_max_tokens_per_run:
            limits.append("RUN_BUDGET_EXHAUSTED")
        return self.reply(
            model,
            usage,
            status="partial" if limits else "completed",
            result=output.model_dump(mode="json"),
            limitations=limits,
        )

    async def step(self, req):
        model = self.s.ai_primary_model
        history = None
        results = None
        iteration = 0
        prior_tools = 0
        secret = self.s.ai_service_token.get_secret_value()
        ctx = req.context.model_dump(mode="json")
        check_input(req)
        if req.state:
            st = decode_state(req.state, secret)
            if (
                st["context"] != ctx
                or st["task"] != req.task
                or st["prompt_version"] != VERSION
            ):
                raise AIError("STATE_CONTEXT_MISMATCH", 409)
            if (
                req.used.requests < st["used"]["requests"]
                or req.used.tokens
                < st["used"]["input_tokens"] + st["used"]["output_tokens"]
                or req.used.tool_calls < st["used"]["tool_calls"]
            ):
                raise AIError("BUDGET_ROLLBACK", 409)
            calls = [ToolCall.model_validate(c) for c in st["calls"]]
            expected = {c.id for c in calls}
            if {r.id for r in req.tool_results} != expected or len(
                req.tool_results
            ) != len(expected):
                raise AIError("TOOL_RESULT_MISMATCH", 422)
            history = st["history"]
            iteration = st["iteration"]
            prior_tools = st["tool_count"]
            # Every returned evidence fragment must be supplied in the new request corpus too.
            known = check_input(req)
            if not set(st["evidence_digests"]) <= set(evidence_digest(req)):
                raise AIError("STATE_EVIDENCE_CHANGED", 409)
            for tr in req.tool_results:
                for e in tr.evidence:
                    if known.get((e.source_record_id, e.locator)) != e:
                        raise AIError("UNKNOWN_TOOL_EVIDENCE")
            results = {r.id: r.model_dump(mode="json") for r in req.tool_results}
        elif req.tool_results:
            raise AIError("UNEXPECTED_TOOL_RESULTS")
        if iteration >= self.s.ai_max_iterations:
            return self.reply(
                model, Usage(), status="partial", limitations=["ITERATION_LIMIT"]
            )
        prompt = prompt_for("agent", req)
        # History and tool results also contribute to the resumed provider context.
        if history is not None:
            prompt = history + json.dumps(results, ensure_ascii=False)
        try:
            out, hist, usage, model = await self.invoke(
                model,
                req,
                prompt,
                self.provider.step,
                req.context,
                history,
                results,
                overhead=900,
            )
        except AIError as exc:
            if exc.code in {
                "RUN_BUDGET_EXHAUSTED",
                "CONTEXT_TOO_LARGE",
                "CONTEXT_BUDGET_EXCEEDED",
            }:
                return self.reply(
                    model, Usage(), status="partial", limitations=[exc.code]
                )
            raise
        if req.used.plus(usage).tokens > self.s.ai_max_tokens_per_run:
            return self.reply(
                model, usage, status="partial", limitations=["RUN_BUDGET_EXHAUSTED"]
            )
        if not isinstance(out, list):
            # Search summaries are not grounded facts; final output via /extract or /analyze.
            return self.reply(
                model, usage, status="completed", result={"search_summary": out}
            )
        if (
            not out
            or prior_tools + len(out) > self.s.ai_max_tool_calls
            or req.used.tool_calls + len(out) > self.s.ai_max_tool_calls
        ):
            return self.reply(
                model, usage, status="partial", limitations=["TOOL_LIMIT"]
            )
        try:
            calls = [validate_call(c, req.context) for c in out]
        except AIError as exc:
            return self.reply(model, usage, status="partial", limitations=[exc.code])
        if len({c.id for c in calls}) != len(calls):
            return self.reply(
                model, usage, status="partial", limitations=["DUPLICATE_TOOL_ID"]
            )
        usage = usage.plus(Usage(tool_calls=len(calls)))
        state = encode_state(
            {
                "context": ctx,
                "task": req.task,
                "history": hist,
                "iteration": iteration + 1,
                "tool_count": prior_tools + len(calls),
                "calls": [c.model_dump(mode="json") for c in calls],
                "used": req.used.plus(usage).model_dump(),
                "prompt_version": VERSION,
                "evidence_digests": evidence_digest(req),
            },
            secret,
        )
        if len(state) > 180000:
            return self.reply(
                model, usage, status="partial", limitations=["STATE_LIMIT"]
            )
        return self.reply(model, usage, status="needs_tools", calls=calls, state=state)
