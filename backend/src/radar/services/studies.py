from copy import deepcopy

from radar.core.exceptions.candidates import CandidateNotFoundError
from radar.core.exceptions.diseases import DiseaseNotFoundError
from radar.core.exceptions.sources import SourceRecordNotFoundError
from radar.core.exceptions.studies import (
    CohortMismatchError,
    CohortNotFoundError,
    StudyAlreadyExistsError,
    StudyNotFoundError,
)
from radar.core.security.principal import CurrentUser
from radar.db.models import Cohort, Study, StudyIdentifier, StudyResult
from radar.repositories.candidates import CandidateRepository
from radar.repositories.diseases import DiseaseRepository
from radar.repositories.source_records import SourceRecordRepository
from radar.repositories.studies import StudyRepository
from radar.schemas.studies import (
    CohortRead,
    StatusObservation,
    StudyCreate,
    StudyDesign,
    StudyEndpoint,
    StudyFields,
    StudyRead,
    StudyResultRead,
)

from ._common import (
    by_id,
    check_records,
    evidence_ids,
    frozen_run,
    items,
    matches,
    mixed_dump,
    operation,
    paginate,
    require,
    require_valid,
)
from .access import AccessService, require_admin


class StudyService:
    def __init__(self, session):
        self.session = session
        self.studies = StudyRepository(session)
        self.candidates = CandidateRepository(session)
        self.diseases = DiseaseRepository(session)
        self.records = SourceRecordRepository(session)

    @operation
    async def get_by_id(self, study_id, run_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_run_read(run_id, current_user)
        _, r = await frozen_run(self.session, run_id)
        return StudyRead.model_validate(
            by_id(items(r, "studies"), study_id, StudyNotFoundError)
        )

    @operation
    async def list(
        self,
        run_id,
        candidate_id=None,
        disease_id=None,
        phase=None,
        status=None,
        limit=20,
        offset=0,
        *,
        current_user: CurrentUser,
    ):
        await AccessService(self.session).require_run_read(run_id, current_user)
        _, r = await frozen_run(self.session, run_id)
        rows = [
            x
            for x in items(r, "studies")
            if matches(x, status=status)
            and (
                phase is None
                or phase == x.get("phase")
                or phase in (x.get("phase_tags") or [])
            )
            and (
                candidate_id is None
                or any(
                    str(y["candidate_id"]) == str(candidate_id) for y in x["candidates"]
                )
            )
            and (
                disease_id is None
                or str(disease_id) in list(map(str, x["disease_ids"]))
            )
        ]
        return paginate(
            StudyRead, sorted(rows, key=lambda x: str(x["id"])), limit, offset
        )

    @operation
    async def list_results(
        self,
        run_id,
        study_id=None,
        cohort_id=None,
        endpoint_type=None,
        limit=20,
        offset=0,
        *,
        current_user: CurrentUser,
    ):
        await AccessService(self.session).require_run_read(run_id, current_user)
        _, r = await frozen_run(self.session, run_id)
        return paginate(
            StudyResultRead,
            sorted(
                [
                    x
                    for x in items(r, "study_results")
                    if matches(
                        x,
                        study_id=study_id,
                        cohort_id=cohort_id,
                        endpoint_type=endpoint_type,
                    )
                ],
                key=lambda x: str(x["id"]),
            ),
            limit,
            offset,
        )

    @operation
    async def list_cohorts(
        self,
        run_id,
        study_id=None,
        disease_id=None,
        kind=None,
        limit=20,
        offset=0,
        *,
        current_user: CurrentUser,
    ):
        await AccessService(self.session).require_run_read(run_id, current_user)
        _, r = await frozen_run(self.session, run_id)
        return paginate(
            CohortRead,
            sorted(
                [
                    x
                    for x in items(r, "cohorts")
                    if matches(x, study_id=study_id, disease_id=disease_id, kind=kind)
                ],
                key=lambda x: str(x["id"]),
            ),
            limit,
            offset,
        )

    async def _validate_design(self, design):
        d = StudyDesign.model_validate(design)
        arms = {x.key for x in d.arms}
        for intervention in d.interventions:
            require_valid(
                set(intervention.arm_keys) <= arms, "Unknown intervention arm key."
            )
            candidate = require(
                await self.candidates.get_by_id(intervention.candidate_id),
                CandidateNotFoundError,
            )
            require_valid(
                intervention.product_key is None
                or intervention.product_key in {x["key"] for x in candidate.products},
                "Unknown intervention product key.",
            )
        await check_records(self.session, evidence_ids(d.model_dump(mode="json")))
        return d

    async def _read_current(self, row):
        row = require(await self.studies.get_with_details(row.id), StudyNotFoundError)
        await self.session.refresh(
            row, attribute_names=["identifiers", "candidate_links", "disease_links"]
        )
        values = {k: getattr(row, k) for k in StudyFields.model_fields}
        from radar.schemas.studies import StudyCandidate, StudyIdentifierRead

        return StudyRead(
            id=row.id,
            **values,
            identifiers=[
                StudyIdentifierRead.model_validate(x) for x in row.identifiers
            ],
            candidates=[StudyCandidate.model_validate(x) for x in row.candidate_links],
            disease_ids=[x.disease_id for x in row.disease_links],
        )

    async def _sync(self, study_id, design):
        desired = {(x.candidate_id, x.role) for x in design.interventions}
        current = {
            (x.candidate_id, x.role)
            for x in await self.studies.list_candidate_links(study_id)
        }
        for candidate, role in current - desired:
            await self.studies.unlink_candidate(study_id, candidate, role)
        for candidate, role in desired - current:
            await self.studies.link_candidate(study_id, candidate, role)

    @operation
    async def _create_internal(self, payload: StudyCreate):
        fields = mixed_dump(
            payload, ("design",), exclude={"identifiers", "candidates", "disease_ids"}
        )
        if payload.design is not None:
            d = await self._validate_design(payload.design)
            if "interventions" in d.model_fields_set:
                require_valid(
                    {(x.candidate_id, x.role) for x in d.interventions}
                    == {(x.candidate_id, x.role) for x in payload.candidates},
                    "Design and candidate roles disagree.",
                )
        require_valid(
            len({(x.source_id, x.external_id) for x in payload.identifiers})
            == len(payload.identifiers),
            "Duplicate study identifier.",
        )
        for identifier in payload.identifiers:
            if await self.studies.get_by_identifier(
                identifier.source_id, identifier.external_id
            ):
                raise StudyAlreadyExistsError()
            record = require(
                await self.records.get_by_id(identifier.source_record_id),
                SourceRecordNotFoundError,
            )
            require_valid(
                record.source_id == identifier.source_id,
                "Identifier evidence source mismatch.",
            )
        for x in payload.candidates:
            require(
                await self.candidates.get_by_id(x.candidate_id), CandidateNotFoundError
            )
        for did in payload.disease_ids:
            require(await self.diseases.get_by_id(did), DiseaseNotFoundError)
        row = await self.studies.add(Study(**fields))
        for x in payload.identifiers:
            await self.studies.add_identifier(
                StudyIdentifier(study_id=row.id, **x.model_dump())
            )
        for x in payload.candidates:
            await self.studies.link_candidate(row.id, x.candidate_id, x.role)
        for did in payload.disease_ids:
            await self.studies.link_disease(row.id, did)
        return await self._read_current(row)

    @operation
    async def create(self, payload: StudyCreate, *, current_user: CurrentUser):
        require_admin(current_user)
        return await self._create_internal(payload)

    @operation
    async def resolve(self, identifiers=(), protocol_number=None, sponsor=None):
        found = {}
        for source_id, external_id in identifiers:
            obj = await self.studies.get_by_identifier(source_id, external_id)
            if obj:
                found[obj.id] = obj
        if found:
            return list(found.values())
        return (
            await self.studies.find_by_protocol(protocol_number, sponsor)
            if protocol_number and sponsor
            else []
        )

    @operation
    async def add_identifier(self, study_id, identifier):
        require(await self.studies.get_for_update(study_id), StudyNotFoundError)
        record = require(
            await self.records.get_by_id(identifier.source_record_id),
            SourceRecordNotFoundError,
        )
        require_valid(
            record.source_id == identifier.source_id,
            "Identifier evidence source mismatch.",
        )
        existing = await self.studies.get_by_identifier(
            identifier.source_id, identifier.external_id
        )
        if existing:
            if existing.id != study_id:
                raise StudyAlreadyExistsError()
            return existing
        return await self.studies.add_identifier(
            StudyIdentifier(study_id=study_id, **identifier.model_dump())
        )

    @operation
    async def update(self, study_id, values):
        row = require(await self.studies.get_for_update(study_id), StudyNotFoundError)
        values = dict(values)
        if "design" in values:
            design = values.pop("design")
            await self.update_design(study_id, design)
        start = values.get("start_date", row.start_date)
        end = values.get("completion_date", row.completion_date)
        require_valid(
            start is None or end is None or start <= end, "Completion precedes start."
        )
        return (
            require(await self.studies.update(study_id, values), StudyNotFoundError)
            if values
            else row
        )

    @operation
    async def update_design(self, study_id, design):
        row = require(await self.studies.get_for_update(study_id), StudyNotFoundError)
        new = StudyDesign.model_validate(design).model_dump(
            mode="json", exclude_unset=True
        )
        merged = {**(row.design or {}), **new}
        d = await self._validate_design(merged)
        old_endpoints = {x["key"]: x for x in (row.design or {}).get("endpoints", [])}
        next_endpoints = {x.key: x.model_dump(mode="json") for x in d.endpoints}
        for result in await self.studies.list_results(study_id):
            if result.endpoint_key:
                require_valid(
                    result.endpoint_key in next_endpoints,
                    "Cannot delete a referenced endpoint.",
                )
                if result.endpoint_key in old_endpoints:
                    old = StudyEndpoint.model_validate(
                        old_endpoints[result.endpoint_key]
                    ).model_dump(mode="json")
                    require_valid(
                        all(
                            old[k] == next_endpoints[result.endpoint_key][k]
                            for k in (
                                "name",
                                "type",
                                "time_frame",
                                "unit",
                                "response_criteria",
                            )
                        ),
                        "Referenced endpoint definition is immutable; use a new key.",
                    )
        if "interventions" in new:
            await self._sync(study_id, d)
        return require(
            await self.studies.update(
                study_id, {"design": d.model_dump(mode="json", exclude_unset=True)}
            ),
            StudyNotFoundError,
        )

    @operation
    async def sync_interventions(self, study_id, interventions):
        return await self.update_design(study_id, {"interventions": interventions})

    def _detect_status_conflict(self, observations):
        # Compare latest observation per registry/card and scope; preserve prior values in history.
        latest = {}
        for x in observations:
            key = (x.get("source_id"), x.get("scope"), x.get("site_name"))
            if key[0] is None:
                key = (x["source_record_id"], *key[1:])
            stamp = x.get("updated_at") or x.get("verified_at") or ""
            if key not in latest or stamp >= latest[key][0]:
                latest[key] = (stamp, x)
        groups = {}
        for _, x in latest.values():
            if x.get("normalized_status"):
                groups.setdefault((x["scope"], x.get("site_name")), set()).add(
                    x["normalized_status"]
                )
        return any(len(v) > 1 for v in groups.values())

    @operation
    async def add_status_observation(self, study_id, observation: StatusObservation):
        row = require(await self.studies.get_for_update(study_id), StudyNotFoundError)
        value = StatusObservation.model_validate(observation).model_dump(mode="json")
        obs = deepcopy((row.design or {}).get("status_observations", []))
        if value not in obs:
            obs.append(value)
        tagged = []
        for x in obs:
            from uuid import UUID

            rec = require(
                await self.records.get_by_id(UUID(str(x["source_record_id"]))),
                SourceRecordNotFoundError,
            )
            tagged.append({**x, "source_id": str(rec.source_id)})
        return await self.update_design(
            study_id,
            {
                "status_observations": obs,
                "status_conflict": self._detect_status_conflict(tagged),
            },
        )

    @operation
    async def upsert_endpoint(self, study_id, endpoint: StudyEndpoint):
        row = require(await self.studies.get_for_update(study_id), StudyNotFoundError)
        endpoint = StudyEndpoint.model_validate(endpoint)
        endpoints = [
            x
            for x in (row.design or {}).get("endpoints", [])
            if x["key"] != endpoint.key
        ] + [endpoint.model_dump(mode="json")]
        return await self.update_design(study_id, {"endpoints": endpoints})

    async def _validate_result(self, row, values):
        require_valid(values.get("study_id") == row.id, "Result study mismatch.")
        if values.get("cohort_id"):
            cohort = require(
                await self.studies.get_cohort(values["cohort_id"]), CohortNotFoundError
            )
            if cohort.study_id != row.id:
                raise CohortMismatchError()
        await check_records(self.session, [values["source_record_id"]])
        require_valid(
            values.get("value") is None or bool(values.get("unit")),
            "Numeric result requires unit.",
        )
        if values.get("endpoint_key"):
            ep = next(
                (
                    x
                    for x in (row.design or {}).get("endpoints", [])
                    if x["key"] == values["endpoint_key"]
                ),
                None,
            )
            require_valid(
                ep is not None and ep["type"] == values["endpoint_type"],
                "Endpoint key or level mismatch.",
            )
        elif (row.design or {}).get("endpoints"):
            require_valid(False, "New results require an endpoint key.")
        arms = (row.design or {}).get("arms", [])
        if arms:
            require_valid(
                values.get("arm") in {a[k] for a in arms for k in ("key", "name")}
                or values.get("arm") == "overall",
                "Unknown study result group; use overall for aggregate results.",
            )
        published = values.get("published_at")
        require_valid(
            published is None or published.utcoffset() is not None,
            "Publication timestamp requires timezone.",
        )

    @operation
    async def add_result(self, values):
        values = dict(values)
        row = require(
            await self.studies.get_for_update(values["study_id"]), StudyNotFoundError
        )
        await self._validate_result(row, values)
        # idempotent exact re-import under study lock; distinct group/time/source remains distinct.
        for old in await self.studies.list_results(row.id):
            if all(getattr(old, k) == v for k, v in values.items()):
                return StudyResultRead.model_validate(old)
        return StudyResultRead.model_validate(
            await self.studies.add_result(StudyResult(**values))
        )

    @operation
    async def create_cohort(self, values):
        values = dict(values)
        require(
            await self.diseases.get_by_id(values["disease_id"]), DiseaseNotFoundError
        )
        if values.get("study_id"):
            require(
                await self.studies.get_by_id(values["study_id"]), StudyNotFoundError
            )
        require_valid(
            (values.get("kind") == "study") == bool(values.get("study_id")),
            "Invalid cohort study linkage.",
        )
        return CohortRead.model_validate(
            await self.studies.create_cohort(Cohort(**values))
        )
