from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import MarketServiceDep
from radar.schemas.common import Page
from radar.schemas.filters import ScenarioFilters
from radar.schemas.market import (
    CalculateRequest,
    CalculationResult,
    ScenarioPatch,
    ScenarioRead,
)

router = APIRouter(prefix="/market", tags=["Market"])


@router.post("/calculate", response_model=CalculationResult, status_code=200)
async def calculate_market(
    payload: CalculateRequest,
    service: MarketServiceDep,
) -> CalculationResult:
    return await service.calculate(payload)


@router.get("/scenarios", response_model=Page[ScenarioRead], status_code=200)
async def list_scenarios(
    filters: Annotated[ScenarioFilters, Query()],
    service: MarketServiceDep,
) -> Page[ScenarioRead]:
    return await service.list(**filters.model_dump())


@router.post("/scenarios", response_model=ScenarioRead, status_code=201)
async def create_scenario(
    payload: CalculateRequest,
    service: MarketServiceDep,
) -> ScenarioRead:
    return await service.create_scenario(payload)


@router.get("/scenarios/{scenario_id}", response_model=ScenarioRead, status_code=200)
async def get_scenario(
    scenario_id: UUID,
    service: MarketServiceDep,
) -> ScenarioRead:
    return await service.get_by_id(scenario_id)


@router.patch("/scenarios/{scenario_id}", response_model=ScenarioRead, status_code=201)
async def recalculate_scenario(
    scenario_id: UUID,
    payload: ScenarioPatch,
    service: MarketServiceDep,
) -> ScenarioRead:
    return await service.recalculate(scenario_id, payload)
