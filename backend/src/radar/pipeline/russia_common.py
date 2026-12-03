"""Bounded shared Russian disease research; all evidence belongs to this run."""
import logging
from datetime import UTC, datetime

from radar.core.config import settings
from radar.core.exceptions.tasks import PermanentError, RateLimitError, StageDeferred, TemporaryError
from radar.pipeline.agent_workflow import checkpoint, region_rows, section_assessment, market_observations
from radar.pipeline.durable_ai import BudgetExhausted
from radar.pipeline.extraction import ai_context
from radar.pipeline.research_web import BROWSER_ROUND_LIMIT, retrieve
from radar.pipeline.retrieval import lexical_shortlist
from radar.pipeline.source_policy import regional_terms
from radar.pipeline.search_budget import disable_search, search_time_available

log = logging.getLogger(__name__)

SEARCHES = (
    ("эпидемиология распространенность число диагностированных пациентов регистр",
     ["rosstat.gov.ru", "minzdrav.gov.ru", "endocrincentr.ru", "endojournals.ru", "cr.minzdrav.gov.ru"]),
    ("клинические рекомендации стандартная терапия доступность лечение",
     ["cr.minzdrav.gov.ru", "minzdrav.gov.ru", "grls.rosminzdrav.ru", "endocrincentr.ru", "endojournals.ru"]),
    ("закупки стоимость упаковки лекарственные препараты стандартной терапии",
     ["zakupki.gov.ru", "grls.rosminzdrav.ru", "minzdrav.gov.ru"]),
)


async def shared_russia_step(attempt, ai, state, collected, pairs, rows, *, registry=None, search=True):
    """One bounded stage. Shared observations are not candidate-specific inputs."""
    shared = state.setdefault("russia_common", {"step": "baseline", "index": 0, "records": []})
    step = shared["step"]
    if step == "done":
        return
    dictionary = attempt.run.parameters["disease_dictionary"]
    context = {**ai_context(attempt), "countries": []}
    name = dictionary["name_en"]
    job = {"name": name, "records": shared["records"], "extra": [], "disease_scope": dictionary}
    index = shared["index"]
    try:
        if step == "baseline":
            local = region_rows(rows, pairs, True)
            sufficient = all(
                lexical_shortlist(job, local, [], (section,), limit=1)
                for section in ("disease_economics", "alternatives")
            )
            shared["step"] = "market" if sufficient or not search else "search"
        elif step == "search":
            if (not search or index >= len(SEARCHES) or state.get("browser_searches", 0) >= BROWSER_ROUND_LIMIT
                    or not search_time_available(attempt.run, state)):
                shared["step"] = "market"
            else:
                task, domains = SEARCHES[index]
                answer = await ai.request("research/search", {
                    "context": {**context, "disease": dictionary["name"]},
                    "domains": domains, "task": (regional_terms(dictionary, "RU") + " " + task)[:500],
                    "mode": "search",
                })
                state["browser_searches"] = state.get("browser_searches", 0) + 1
                state["outputs"].append({"role": "russia_disease_researcher", "response": answer})
                shared["urls"] = (answer.get("result") or {}).get("urls", [])[:5]
                shared["index"] += 1
                shared["step"] = "fetch" if shared["urls"] else "search"
        elif step == "fetch":
            ids, notes = await retrieve(attempt, pairs, collected, shared.pop("urls", []), registry=registry)
            shared["records"] = sorted(set(shared["records"]) | set(ids))
            state["notes"].extend(notes)
            shared["step"] = "search"
        elif step == "market":
            corpus = lexical_shortlist(job, region_rows(rows, pairs, True), [], ("disease_economics",), limit=2 if shared.get("market_retry") else 3)
            if corpus:
                answer = await ai.analyze("market-evidence", context, corpus,
                    f"Candidate_name must be {name[:120]}. Analyze the DISEASE in Russia, not a drug. Extract explicit Russian patient counts, prevalence, age groups, access, procurement volumes and alternative prices. Preserve denominator, population, currency and exact quotes; no extrapolation.")
                state["outputs"].append({"role": "russia_disease_market", "response": answer})
                shared["observations"] = market_observations(answer, name, corpus, scope="disease")
            if not shared.get("observations"):
                state["notes"].append("Russian disease market: no grounded numeric observations")
            shared["step"] = "alternatives"
        elif step == "alternatives":
            corpus = lexical_shortlist(job, region_rows(rows, pairs, True), [], ("alternatives",), limit=3)
            if corpus:
                answer = await ai.analyze("candidate-section", context, corpus,
                    f"Candidate: {name[:120]}. Disease-level Russian standard treatment, not candidate approval. Requested sections: alternatives. Give exact cited Russian claims; do not infer availability.")
                state["outputs"].append({"role": "russia_disease_analyst", "response": answer})
                shared["assessment"] = section_assessment(answer, job, corpus, ("alternatives",))
            if not shared.get("assessment"):
                state["notes"].append("Russian disease treatment: no grounded claims")
            shared["step"] = "done"
        else:
            shared["step"] = "done"
    except (BudgetExhausted, RateLimitError, PermanentError, TemporaryError) as exc:
        # Optional common research must not monopolize the remaining candidate time.
        log.info("shared_russia_incomplete stage=%s error=%s", step, type(exc).__name__)
        state["notes"].append(f"Russian disease research incomplete at {step}: {type(exc).__name__}")
        if step == "search" and disable_search(state, exc):
            shared["step"] = "market"
        elif step == "search":
            shared["index"] += 1
        elif step == "fetch":
            shared["step"] = "search"
        elif step == "market":
            if getattr(exc, "code", None) in {"MODEL_OUTPUT_INVALID", "PROVIDER_REJECTED"} and not shared.get("market_retry"):
                shared["market_retry"] = True
            else:
                shared["step"] = "alternatives"
        else:
            shared["step"] = "done"
    await checkpoint(attempt, state, collected, stage="researching" if step in {"search", "fetch"} else "analyzing")
    raise StageDeferred(0)
