from sqlalchemy.exc import IntegrityError

from radar.core.exceptions.candidates import CandidateNotFoundError
from radar.core.exceptions.diseases import DiseaseNotFoundError
from radar.core.exceptions.events import EventNotFoundError, EventNotInRunError
from radar.core.exceptions.studies import StudyNotFoundError
from radar.core.security.principal import CurrentUser
from radar.db.models import Event
from radar.repositories.candidates import CandidateRepository
from radar.repositories.diseases import DiseaseRepository
from radar.repositories.events import EventRepository
from radar.repositories.studies import StudyRepository
from radar.schemas.events import EventRead

from ._common import (
    by_id,
    check_records,
    digest,
    frozen_run,
    items,
    matches,
    operation,
    paginate,
    require,
    require_valid,
)
from .access import AccessService


class EventService:
    def __init__(self, session):
        self.session = session
        self.events = EventRepository(session)
        self.candidates = CandidateRepository(session)
        self.studies = StudyRepository(session)
        self.diseases = DiseaseRepository(session)

    @operation
    async def get_by_id(self, event_id, run_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_run_read(run_id, current_user)
        _, r = await frozen_run(self.session, run_id)
        return EventRead.model_validate(
            by_id(items(r, "events"), event_id, EventNotInRunError)
        )

    @operation
    async def list(
        self,
        run_id,
        candidate_id=None,
        study_id=None,
        disease_id=None,
        kind=None,
        country=None,
        signal=None,
        limit=20,
        offset=0,
        *,
        source_id=None,
        phase=None,
        study_status=None,
        date_from=None,
        date_to=None,
        date_precision=None,
        current_user: CurrentUser,
    ):
        await AccessService(self.session).require_run_read(run_id, current_user)
        from .radar_filters import event_matches

        _, r = await frozen_run(self.session, run_id)
        rows = [
            x
            for x in items(r, "events")
            if matches(
                x,
                candidate_id=candidate_id,
                study_id=study_id,
                disease_id=disease_id,
                kind=kind,
                country=country,
                signal=signal,
            )
            and event_matches(
                r,
                x,
                source_id=source_id,
                phase=phase,
                study_status=study_status,
                date_from=date_from,
                date_to=date_to,
                date_precision=date_precision,
            )
        ]
        rows.sort(key=lambda x: str(x["id"]))
        rows.sort(key=lambda x: x.get("event_date") or "", reverse=True)
        return paginate(EventRead, rows, limit, offset)

    def _calculate_fingerprint(self, values):
        return digest(
            {
                k: str(values[k]) if values.get(k) is not None else None
                for k in (
                    "candidate_id",
                    "study_id",
                    "disease_id",
                    "kind",
                    "country",
                    "event_date",
                    "date_precision",
                    "publication_date",
                )
            }
        )

    async def _validate_event(self, values, record_ids):
        require(
            await self.candidates.get_by_id(values["candidate_id"]),
            CandidateNotFoundError,
        )
        if values.get("study_id"):
            require(
                await self.studies.get_by_id(values["study_id"]), StudyNotFoundError
            )
        if values.get("disease_id"):
            require(
                await self.diseases.get_by_id(values["disease_id"]),
                DiseaseNotFoundError,
            )
        require_valid(bool(record_ids), "Event requires evidence.")
        require_valid(
            values.get("date_precision") == "unknown"
            or values.get("event_date") is not None,
            "Event date is required for known precision.",
        )
        await check_records(self.session, record_ids)

    @operation
    async def upsert(self, values, record_ids):
        values = dict(values)
        await self._validate_event(values, record_ids)
        values["fingerprint"] = self._calculate_fingerprint(values)
        row = await self.events.get_by_fingerprint(values["fingerprint"])
        if row is None:
            try:
                async with self.session.begin_nested():
                    row = await self.events.add(Event(**values))
            except IntegrityError as exc:
                if getattr(exc.orig, "sqlstate", None) != "23505":
                    raise
                row = require(
                    await self.events.get_by_fingerprint(values["fingerprint"]),
                    EventNotFoundError,
                )
        # Never overwrite conflicting evidence silently; different signals need explicit review.
        require_valid(
            row.signal == values.get("signal", "unknown"),
            "Conflicting event signal requires review.",
        )
        await self.events.link_records(row.id, record_ids)
        return row

    async def create(self, values, record_ids):
        return await self.upsert(values, record_ids)

    @operation
    async def add_evidence(self, event_id, record_ids):
        require(await self.events.get_by_id(event_id), EventNotFoundError)
        await check_records(self.session, record_ids)
        await self.events.link_records(event_id, record_ids)

    @operation
    async def list_evidence(self, event_id, run_id, *, current_user: CurrentUser):
        return (
            await self.get_by_id(event_id, run_id, current_user=current_user)
        ).evidence
