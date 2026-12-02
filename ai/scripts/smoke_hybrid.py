"""Check configured free-tier providers. No keys or raw documents are printed."""
import argparse
import asyncio
import json

from radar_ai.core.config import Settings
from radar_ai.providers.hybrid import HybridProvider
from radar_ai.schemas.contracts import CandidateSection


async def main(agent=False, embeddings=False):
    settings = Settings()
    if not settings.groq_api_key or not settings.tavily_api_key:
        raise RuntimeError("Both Groq and Tavily keys are required")
    provider = HybridProvider(settings)
    try:
        # A synthetic contract, not a medical conclusion.
        result, usage = await provider.structured(
            settings.ai_primary_model,
            "Candidate TEST_ONLY. No clinical evidence is available. Return candidate_name TEST_ONLY, empty claims and one limitation.",
            CandidateSection, {},
        )
        assert result.candidate_name == "TEST_ONLY" and not result.claims
        print("Groq structured output OK:", settings.ai_primary_model, usage.model_dump())
        prompt = "Find original trial registry records.\nINPUT DATA:\n" + json.dumps({
            "disease": "congenital adrenal hyperplasia",
            "task": "crinecerfont clinical trial registry",
            "period_start": "2023-01-01",
            "period_end": "2026-01-01",
            "countries": ["US"],
        })
        for mode in ["tavily:search"] + (["tavily:agent"] if agent else []):
            urls, usage = await provider.research(mode, prompt)
            if not urls:
                raise RuntimeError(f"No leads from {mode}")
            print(mode, "OK; leads=", len(urls), "usage=", usage.model_dump())
        if embeddings:
            vectors, usage = await provider.embeddings(settings.ai_embedding_model, [
                "Synthetic pharmacology test query", "Synthetic trial document"
            ])
            assert len(vectors) == 2 and all(len(v) == 1024 for v in vectors)
            print("Local embedding OK; dimensions=1024")
    finally:
        await provider.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", action="store_true", help="Also test the Groq search planner")
    parser.add_argument("--embeddings", action="store_true", help="Also test optional local BGE-M3")
    args = parser.parse_args()
    asyncio.run(main(args.agent, args.embeddings))
