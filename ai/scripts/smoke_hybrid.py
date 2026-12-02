"""Run inside AI container; makes a few real paid calls. Never print keys."""
import argparse
import asyncio
import json

from radar_ai.core.config import Settings
from radar_ai.providers.hybrid import HybridProvider
from radar_ai.schemas.contracts import CandidateSection


async def main(agent=False):
    settings = Settings()
    if not settings.qwen_api_key or not settings.perplexity_api_key:
        raise RuntimeError("Both provider keys are required")
    provider = HybridProvider(settings)
    try:
        prompt = "Find original trial registry records.\nINPUT DATA:\n" + json.dumps({
            "disease": "congenital adrenal hyperplasia",
            "task": "crinecerfont clinical trial registry",
            "period_start": "2023-01-01",
            "period_end": "2026-01-01",
            "countries": ["US"],
        })
        modes = ["perplexity:search"] + (["perplexity:agent"] if agent else [])
        for mode in modes:
            urls, usage = await provider.research(mode, prompt)
            if not urls:
                raise RuntimeError(f"No leads from {mode}")
            print(mode, "OK; leads=", len(urls), "usage=", usage.model_dump())
        vectors, usage = await provider.embeddings(settings.qwen_embedding_model, [
            "Synthetic pharmacology test query", "Synthetic trial document"
        ])
        assert len(vectors) == 2 and all(len(v) == 1024 for v in vectors)
        print("Qwen embedding OK; dimensions=1024; usage=", usage.model_dump())
        result, usage = await provider.structured(
            settings.ai_primary_model,
            "Synthetic contract probe: Candidate TEST_ONLY. No clinical evidence is available. "
            "Return candidate_name TEST_ONLY, empty claims, and one limitation stating evidence is absent.",
            CandidateSection, {},
        )
        assert result.candidate_name == "TEST_ONLY" and not result.claims
        print("Qwen structured output OK; usage=", usage.model_dump())
    finally:
        await provider.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", action="store_true", help="Also make one paid Agent API call")
    asyncio.run(main(parser.parse_args().agent))
