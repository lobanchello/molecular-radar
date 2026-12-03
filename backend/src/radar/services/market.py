from decimal import Decimal, InvalidOperation, localcontext
from unicodedata import normalize

from radar.core.exceptions.claims import EvidenceNotInSnapshotError
from radar.core.exceptions.dossiers import DossierNotFoundError
from radar.core.exceptions.market import (
    InvalidMarketInputsError,
    ScenarioNotFoundError,
    ScenarioVersionConflictError,
)
from radar.core.security.principal import CurrentUser
from radar.db.models import MarketScenario
from radar.market.calculator import calculate, floor
from radar.market.scenario_builder import (
    build_scenarios,
    sensitivity,
    uniform_plan,
    with_uniform_plan,
)
from radar.repositories.dossiers import DossierRepository
from radar.repositories.market import MarketScenarioRepository
from radar.repositories.snapshots import SnapshotRepository
from radar.schemas.market import (
    CalculateRequest,
    MarketInputs,
    ScenarioPatch,
    ScenarioPlanRequest,
    ScenarioPlanResult,
    ScenarioRead,
)

from ._common import operation, page, require, utcnow
from .access import AccessService
from .reviews import ReviewService


def comparable_dose_unit(unit):
    value = normalize("NFKC", unit).casefold().strip()
    return {
        "мг": "mg",
        "г": "g",
        "мкг": "μg",
        "mcg": "μg",
        "мл": "ml",
        "л": "l",
        "ме": "iu",
    }.get(value, value)


def market_error(code, path, *, parameters=None, message=None):
    return InvalidMarketInputsError(message, details={
        "fields": [{"field": ["body", *path], "code": code, "parameters": parameters}]
    })


def validate_manual_plan(inputs):
    with localcontext() as context:
        context.prec = 50
        eligible = floor(Decimal(inputs.population) * inputs.eligibility_share)
        accessible = floor(Decimal(eligible) * inputs.access_share)
        limit = floor(Decimal(accessible) * inputs.uptake_share)
    total = 0
    for index, count in enumerate(inputs.monthly_new_patients):
        path = ["inputs", "monthly_new_patients", index]
        if count and index + 1 < inputs.launch_month:
            raise market_error("BEFORE_LAUNCH", path)
        total += count
        if total > limit:
            raise market_error("PLAN_LIMIT", path, parameters={"limit": limit})


def parameter_range(key, evidence, value):
    bounds = evidence.range
    if not isinstance(value, (int, Decimal)):
        return  # A textual or monthly parameter has no scalar numerical range.
    if isinstance(bounds, dict) and ({"min", "max"} & bounds.keys()):
        pair = (bounds.get("min"), bounds.get("max"))
    elif isinstance(bounds, list) and len(bounds) == 2:
        pair = bounds
    else:
        return  # Free-text ranges remain valid evidence annotations.
    try:
        lower, upper = (Decimal(str(item)) for item in pair)
        if not lower.is_finite() or not upper.is_finite() or lower > upper:
            raise ValueError
    except (KeyError, InvalidOperation, ValueError) as exc:
        raise market_error("INVALID_RANGE", ["inputs", "parameter_evidence", key, "range"]) from exc
    if not lower <= value <= upper:
        raise market_error("RANGE_EXCLUDES_BASE", ["inputs", "parameter_evidence", key, "range"])


def requested_inputs(payload):
    if not payload.auto_plan:
        validate_manual_plan(payload.inputs)
        return payload.inputs
    if "uptake_share" not in payload.inputs.parameter_evidence:
        raise InvalidMarketInputsError("An automatic plan requires a documented uptake share.")
    return with_uniform_plan(payload.inputs)


class MarketService:
    def __init__(self, session):
        self.session = session
        self.market = MarketScenarioRepository(session)
        self.dossiers = DossierRepository(session)
        self.snapshots = SnapshotRepository(session)
        self.reviews = ReviewService(session)

    async def _validate_inputs(self, dossier, inputs):
        cohort = dossier.content.get("target_cohort")
        if (
            not dossier.cohort_id
            or not isinstance(cohort, dict)
            or cohort.get("kind") != "russian_target"
            or str(cohort.get("disease_id")) != str(dossier.disease_id)
            or str(cohort.get("id")) != str(dossier.cohort_id)
        ):
            raise market_error("MARKET_COHORT", ["dossier_id"])
        # Evidence for numerical and dimensional assumptions, not for constant RUB itself.
        required = set(MarketInputs.model_fields) - {"parameter_evidence", "currency", "mode"}
        missing = required - inputs.parameter_evidence.keys()
        if missing:
            raise InvalidMarketInputsError("Parameter evidence is incomplete: " + ", ".join(sorted(missing)))
        insufficient = []
        for key in required:
            basis = inputs.parameter_evidence[key]
            if basis.origin == "ai" and not basis.confirmed:
                raise market_error(
                    "EVIDENCE_CONFIRMATION", ["inputs", "parameter_evidence", key, "confirmed"],
                    message=f"AI assumption requires user confirmation: {key}.",
                )
            if inputs.mode != "evidence":
                continue
            if key == "monthly_new_patients" and basis.origin == "derived":
                if inputs.monthly_new_patients != uniform_plan(inputs):
                    insufficient.append(key)
                continue
            supported = basis.confirmed and (
                basis.origin == "user_verified"
                or (basis.origin in {"source", "derived"} and basis.source_record_id is not None)
            )
            if not supported or (key in {"population", "net_price"} and basis.geography != "RU"):
                insufficient.append(key)
        if insufficient:
            raise InvalidMarketInputsError("Evidence mode requires confirmed inputs: " + ", ".join(sorted(insufficient)), details={"fields": [
                {"field": ["body", "inputs", "parameter_evidence", key, "confirmed"], "code": "EVIDENCE_CONFIRMATION"}
                for key in sorted(insufficient)
            ]})
        for key, e in inputs.parameter_evidence.items():
            if key.endswith("_share") and not e.denominator:
                raise InvalidMarketInputsError("Shares require a denominator.")
            if e.date > utcnow().date() or (e.source_date and e.source_date > utcnow().date()):
                raise InvalidMarketInputsError(
                    "Evidence assessment date cannot be in the future."
                )
            if key in {"daily_dose", "package_amount"}:
                unit = e.unit.split("/", 1)[0]
                if comparable_dose_unit(unit) != comparable_dose_unit(inputs.dose_unit):
                    raise InvalidMarketInputsError(
                        f"Evidence units and dose unit differ for {key}."
                    )
            if key in required:
                parameter_range(key, e, getattr(inputs, key))
            if e.source_record_id and not await self.snapshots.contains_record(
                dossier.snapshot_id, e.source_record_id
            ):
                raise EvidenceNotInSnapshotError()

    @operation
    async def calculate(self, payload: CalculateRequest, *, current_user: CurrentUser):
        await AccessService(self.session).require_dossier_write(
            payload.dossier_id, current_user
        )
        dossier = require(
            await self.dossiers.get_by_id(payload.dossier_id), DossierNotFoundError
        )
        inputs = requested_inputs(payload)
        await self._validate_inputs(dossier, inputs)
        return calculate(inputs)

    async def _save(self, dossier, kind, inputs, latest):
        await self._validate_inputs(dossier, inputs)
        result = calculate(inputs)
        row = await self.market.add(
            MarketScenario(
                dossier_id=dossier.id,
                cohort_id=dossier.cohort_id,
                kind=kind,
                version=latest.version + 1 if latest else 1,
                inputs=inputs.model_dump(mode="json"),
                formula_version=result.formula_version,
                results=result.results.model_dump(mode="json"),
            )
        )
        return ScenarioRead.model_validate(row)

    @operation
    async def create_scenario(
        self, payload: CalculateRequest, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_dossier_write(
            payload.dossier_id, current_user
        )
        dossier = require(
            await self.dossiers.get_for_update(payload.dossier_id), DossierNotFoundError
        )
        latest = await self.market.get_latest_version(dossier.id, payload.kind)
        return await self._save(dossier, payload.kind, requested_inputs(payload), latest)

    @operation
    async def prepare_scenarios(self, payload: ScenarioPlanRequest, *, current_user: CurrentUser):
        await AccessService(self.session).require_dossier_write(payload.dossier_id, current_user)
        dossier = require(await self.dossiers.get_for_update(payload.dossier_id), DossierNotFoundError)
        if payload.inputs.mode != "forecast":
            raise InvalidMarketInputsError("Ranges are available in forecast mode.")
        await self._validate_inputs(dossier, payload.inputs)
        try:
            inputs = build_scenarios(payload.inputs)
        except ValueError as exc:
            raise InvalidMarketInputsError("Invalid scenario ranges or units.") from exc
        # Prepare all three drafts atomically as versioned scenarios, preserving audit history.
        saved = []
        for kind, values in inputs.items():
            latest = await self.market.get_latest_version(dossier.id, kind)
            dto = await self._save(dossier, kind, values, latest)
            if latest:
                await self.reviews.record(
                    entity_type="market_scenario", entity_id=dto.id, dossier_id=dossier.id,
                    operation="edit", actor=current_user.username, reason=payload.reason,
                    before=ScenarioRead.model_validate(latest).model_dump(mode="json"),
                    after=dto.model_dump(mode="json"),
                )
            saved.append(dto)
        return ScenarioPlanResult(
            scenarios=saved,
            sensitivity=sensitivity(inputs["base"]),
            limitations=[
                "Параметры без диапазона одинаковы во всех сценариях.",
                "Подключение пациентов равномерно распределено между месяцами после запуска.",
                "Границы цены, доступа и проникновения заданы независимо. Совместную реалистичность оценивает исследователь.",
            ],
        )

    @operation
    async def recalculate(
        self, scenario_id, payload: ScenarioPatch, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_scenario_write(
            scenario_id, current_user
        )
        old = require(await self.market.get_by_id(scenario_id), ScenarioNotFoundError)
        dossier = require(
            await self.dossiers.get_for_update(old.dossier_id), DossierNotFoundError
        )
        latest = await self.market.get_latest_version(dossier.id, old.kind)
        if latest.id != old.id:
            raise ScenarioVersionConflictError()
        dto = await self._save(dossier, old.kind, requested_inputs(payload), latest)
        await self.reviews.record(
            entity_type="market_scenario",
            entity_id=dto.id,
            dossier_id=dossier.id,
            operation="edit",
            actor=current_user.username,
            reason=payload.reason,
            before=ScenarioRead.model_validate(old).model_dump(mode="json"),
            after=dto.model_dump(mode="json"),
        )
        return dto

    @operation
    async def get_by_id(self, scenario_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_scenario_read(
            scenario_id, current_user
        )
        return ScenarioRead.model_validate(
            require(await self.market.get_by_id(scenario_id), ScenarioNotFoundError)
        )

    @operation
    async def list(
        self, dossier_id, kind=None, limit=20, offset=0, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_dossier_read(dossier_id, current_user)
        rows, total = await self.market.list_by_dossier(
            dossier_id=dossier_id, kind=kind, limit=limit, offset=offset
        )
        return page(ScenarioRead, rows, total, limit, offset)

    @operation
    async def list_versions(self, dossier_id, kind, *, current_user: CurrentUser):
        await AccessService(self.session).require_dossier_read(dossier_id, current_user)
        return [
            ScenarioRead.model_validate(x)
            for x in await self.market.list_versions(dossier_id, kind)
        ]
