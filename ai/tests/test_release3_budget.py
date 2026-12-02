import asyncio
from types import SimpleNamespace

from radar_ai.core.budget import BudgetManager


def test_independent_model_reservations():
    async def run():
        manager = BudgetManager(SimpleNamespace(ai_tpm=8000, ai_tpd=200000, ai_rpm=30, ai_rpd=1000))
        await manager.reserve("primary", 8000)
        model, reservation = await manager.reserve_any(["primary", "complex", "fast"], 2000)
        assert model == "complex"
        await manager.reconcile(reservation, 1000)
        await manager.block("complex", 60)
        model, _ = await manager.reserve_any(["primary", "complex", "fast"], 2000)
        assert model == "fast"
    asyncio.run(run())
