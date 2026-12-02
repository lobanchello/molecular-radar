"""Opt-in integration tests. Use only a separate migrated PostgreSQL test DB."""

import asyncio
import os
import sys
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from radar.api.exception_handlers import register_exception_handlers
from radar.api.router import api_router
from radar.core.exceptions.auth import (
    AuthenticationError,
    ForbiddenError,
    UsernameConflictError,
)
from radar.core.exceptions.base import NotFoundError
from radar.core.security.principal import CurrentUser
from radar.core.security.tokens import TokenCodec
from radar.db.models import (
    Candidate,
    Disease,
    Dossier,
    Run,
    Snapshot,
    SnapshotRecord,
    Source,
    SourceRecord,
    User,
)
from radar.dependencies import get_current_user, get_session
from radar.repositories.users import UserRepository
from radar.schemas.auth import UserRegister
from radar.schemas.dossiers import TargetCohortCreate
from radar.schemas.exports import ExportRequest
from radar.schemas.users import UserPatch
from radar.services.access import AccessService
from radar.services.auth import AuthService
from radar.services.dossiers import DossierService
from radar.services.exports import ExportService
from radar.services.runs import RunService
from radar.services.snapshots import SnapshotService
from radar.services.sources import SourceService
from radar.services.users import UserService

PASSWORD = "Integration password ! 2026"


def run(coro):
    return asyncio.run(
        coro,
        loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
    )


@pytest.fixture
def url():
    value = os.getenv("RADAR_CLINICAL_TEST_DATABASE_URL")
    if not value:
        pytest.skip("Configure a separate PostgreSQL database migrated to head.")
    if not value.startswith(("postgresql://", "postgresql+psycopg://")):
        pytest.fail("A separate PostgreSQL/psycopg test database is required.")
    return value.replace("postgresql://", "postgresql+psycopg://", 1)


def new_codec():
    return TokenCodec(
        SimpleNamespace(
            jwt_secret_key=SecretStr("test-only-" + uuid4().hex + uuid4().hex),
            jwt_audience="test-radar",
            access_token_expire_minutes=60,
            refresh_token_expire_days=7,
        )
    )


def test_sessions_rotation_replay_logout_and_disable(url, caplog):
    async def work():
        engine = create_async_engine(url, hide_parameters=True, echo=True)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        codec = new_codec()
        name = "auth_" + uuid4().hex
        admin_name = "admin_" + uuid4().hex
        ids = []

        async def service(method, *args):
            async with sessions() as db:
                return await getattr(AuthService(db, codec), method)(*args)

        try:
            user = await service(
                "register",
                UserRegister(username=name, password=PASSWORD, role="researcher"),
            )
            ids.append(user.id)
            with pytest.raises(UsernameConflictError):
                await service(
                    "register",
                    UserRegister(
                        username=name.upper(), password=PASSWORD, role="viewer"
                    ),
                )
            async with sessions() as db, db.begin():
                row = await UserRepository(db).insert_user(
                    username=admin_name,
                    password_hash="$argon2id$test-admin-fixture",
                    role="admin",
                )
                ids.append(row.id)
                admin_id = row.id
                saved = await UserRepository(db).get_by_username(name.upper())
                assert (
                    saved.password_hash.startswith("$argon2id$")
                    and PASSWORD not in saved.password_hash
                )
                assert (
                    saved.password_hash not in caplog.text
                    and PASSWORD not in caplog.text
                )
            for u, p in (
                (name, "Incorrect long password"),
                ("missing_" + uuid4().hex, PASSWORD),
            ):
                with pytest.raises(AuthenticationError):
                    await service("login", u, p)
            a = await service("login", name.upper(), PASSWORD)
            b = await service("login", name, PASSWORD)
            first = await service("authenticate", a.access_token)
            second = await service("authenticate", b.access_token)
            assert first.session_id != second.session_id
            with pytest.raises(AuthenticationError):
                await service("authenticate", a.refresh_token)
            with pytest.raises(AuthenticationError):
                await service("refresh", a.access_token)
            # Both calls use separate DB sessions and contend on the same row.
            outcomes = await asyncio.gather(
                service("refresh", a.refresh_token),
                service("refresh", a.refresh_token),
                return_exceptions=True,
            )
            good = [x for x in outcomes if not isinstance(x, BaseException)]
            bad = [x for x in outcomes if isinstance(x, AuthenticationError)]
            assert len(good) == 1 and len(bad) == 1, [
                type(x).__name__ for x in outcomes
            ]
            for token in (a.access_token, good[0].access_token):
                with pytest.raises(AuthenticationError):
                    await service("authenticate", token)
            with pytest.raises(AuthenticationError):
                await service("refresh", good[0].refresh_token)
            assert (
                await service("authenticate", b.access_token)
            ).session_id == second.session_id
            # A normal refresh does not invalidate the current session's earlier access token.
            c = await service("refresh", b.refresh_token)
            assert (
                await service("authenticate", c.access_token)
            ).session_id == second.session_id
            assert (
                await service("authenticate", b.access_token)
            ).session_id == second.session_id
            d = await service("login", name, PASSWORD)
            await service("logout", second)
            for method, token in (
                ("authenticate", b.access_token),
                ("authenticate", c.access_token),
                ("refresh", c.refresh_token),
            ):
                with pytest.raises(AuthenticationError):
                    await service(method, token)
            assert (await service("authenticate", d.access_token)).id == user.id
            async with sessions() as db:
                admin = CurrentUser(admin_id, admin_name, "admin", uuid4())
                await UserService(db).update(user.id, UserPatch(role="viewer"), admin)
            assert (await service("authenticate", d.access_token)).role == "viewer"
            async with sessions() as db:
                await UserService(db).update(user.id, UserPatch(is_active=False), admin)
            for method, args in [
                ("authenticate", (d.access_token,)),
                ("refresh", (d.refresh_token,)),
                ("login", (name, PASSWORD)),
            ]:
                with pytest.raises(AuthenticationError):
                    await service(method, *args)
        finally:
            async with sessions.begin() as db:
                await db.execute(delete(User).where(User.id.in_(ids)))
            await engine.dispose()

    run(work())


def test_acl_owner_sharing_lists_and_nested_resources(url):
    async def work():
        engine = create_async_engine(url, hide_parameters=True)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        # One explicit rollback transaction; no persistent fixtures.
        async with sessions() as db, db.begin():
            now = datetime.now(UTC)
            today = now.date()
            unique = uuid4().hex
            users = []
            for role in ("researcher", "viewer", "researcher", "admin"):
                row = User(
                    id=uuid4(),
                    username="acl_" + uuid4().hex,
                    password_hash="$argon2id$fixture",
                    role=role,
                    is_active=True,
                )
                db.add(row)
                users.append(CurrentUser(row.id, row.username, role, uuid4()))
            disease = Disease(id=uuid4(), name=unique, name_en=unique)
            db.add(disease)
            await db.flush()
            owner, viewer, outsider, admin = users
            snap = Snapshot(id=uuid4(), as_of=today, kind="observed", frozen_at=now)
            db.add(snap)
            candidate = Candidate(
                id=uuid4(), name="fixture", product_type="small_molecule"
            )
            db.add(candidate)
            source = Source(
                id=uuid4(),
                name=unique,
                base_url="https://example.test",
                kind="registry",
                access_method="import",
            )
            db.add(source)
            await db.flush()
            record = SourceRecord(
                id=uuid4(),
                source_id=source.id,
                external_id=unique,
                url="https://example.test/record",
                content="private-fixture",
                content_hash="a" * 64,
            )
            db.add(record)
            await db.flush()
            db.add(SnapshotRecord(snapshot_id=snap.id, source_record_id=record.id))
            report = Run(
                id=uuid4(),
                owner_id=owner.id,
                snapshot_id=snap.id,
                disease_id=disease.id,
                period_start=today,
                period_end=today,
                as_of=today,
                status="completed",
                result={
                    k: []
                    for k in (
                        "candidates",
                        "events",
                        "studies",
                        "cohorts",
                        "study_results",
                        "patents",
                        "alternatives",
                        "record_ids",
                    )
                },
            )
            other = Run(
                id=uuid4(),
                owner_id=outsider.id,
                disease_id=disease.id,
                period_start=today,
                period_end=today,
                as_of=today,
            )
            db.add_all([report, other])
            await db.flush()
            dossier = Dossier(
                id=uuid4(),
                run_id=report.id,
                candidate_id=candidate.id,
                disease_id=disease.id,
                snapshot_id=snap.id,
                content={
                    "run_id": str(report.id),
                    "limitations": [],
                    **dict.fromkeys(
                        (
                            "passport",
                            "target_cohort",
                            "clinical_evidence",
                            "comparability",
                            "russian_alternatives",
                            "patent_assessment",
                            "technology",
                            "world_context",
                        )
                    ),
                },
            )
            db.add(dossier)
            await db.flush()
            access = AccessService(db)
            for user in (viewer, outsider, admin):
                with pytest.raises(NotFoundError):
                    await access.require_run_read(report.id, user)
                with pytest.raises(NotFoundError):
                    await access.grant(report.id, user.username, user)
                with pytest.raises(NotFoundError):
                    await access.revoke(report.id, user.id, user)
                with pytest.raises(NotFoundError):
                    await SourceService(db).get_record(record.id, current_user=user)
                with pytest.raises(NotFoundError):
                    await DossierService(db).get_by_id(dossier.id, current_user=user)
                with pytest.raises(NotFoundError):
                    await ExportService(db).export(
                        ExportRequest(
                            resource_type="run",
                            resource_id=report.id,
                            format="xlsx",
                        ),
                        current_user=user,
                    )
            app = FastAPI()
            register_exception_handlers(app)
            app.include_router(api_router, prefix="/api/v1")
            app.dependency_overrides[get_current_user] = lambda: viewer
            app.dependency_overrides[get_session] = lambda: db
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                for resource, resource_id in (
                    ("runs", report.id),
                    ("dossiers", dossier.id),
                    ("snapshots", snap.id),
                    ("source-records", record.id),
                ):
                    hidden = await client.get(f"/api/v1/{resource}/{resource_id}")
                    missing = await client.get(f"/api/v1/{resource}/{uuid4()}")
                    assert hidden.status_code == missing.status_code == 404
                    assert hidden.json() == missing.json()
                admin_route = await client.get("/api/v1/users")
                assert admin_route.status_code == 404
            assert (
                await RunService(db).list(disease_id=disease.id, current_user=owner)
            ).total == 1
            assert (
                await RunService(db).list(disease_id=disease.id, current_user=viewer)
            ).total == 0
            assert (
                await RunService(db).list(disease_id=disease.id, current_user=admin)
            ).total == 0
            await access.grant(report.id, viewer.username.upper(), owner)
            assert (
                await RunService(db).list(disease_id=disease.id, current_user=viewer)
            ).total == 1
            assert (
                await RunService(db).get_by_id(report.id, current_user=viewer)
            ).id == report.id
            assert (
                await SnapshotService(db).get_by_id(snap.id, current_user=viewer)
            ).run_ids == [report.id]
            assert (
                await SourceService(db).get_record(record.id, current_user=viewer)
            ).content == "private-fixture"
            assert (
                await DossierService(db).list(
                    candidate_id=candidate.id, current_user=viewer
                )
            ).total == 1
            assert (
                await ExportService(db).export(
                    ExportRequest(
                        resource_type="run", resource_id=report.id, format="xlsx"
                    ),
                    current_user=viewer,
                )
            ).media_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            with pytest.raises(ForbiddenError):
                await access.require_run_write(report.id, viewer)
            with pytest.raises(ForbiddenError):
                await access.grant(report.id, outsider.username, viewer)
            with pytest.raises(ForbiddenError):
                await access.revoke(report.id, viewer.id, viewer)
            cohort_input = TargetCohortCreate(
                reason="Проверка формирования когорты",
                expected_cohort_id=None,
                name="Российская тестовая когорта",
                assessment_date=today,
                source_record_id=record.id,
                population=100,
                population_min=80,
                population_max=130,
            )
            with pytest.raises(ForbiddenError):
                await DossierService(db).create_target_cohort(
                    dossier.id, cohort_input, current_user=viewer
                )
            updated = await DossierService(db).create_target_cohort(
                dossier.id, cohort_input, current_user=owner
            )
            assert updated.cohort_id is not None
            assert updated.snapshot_id == snap.id
            assert updated.content.target_cohort["criteria"]["population"] == 100
            did, rid = disease.id, report.id
            await access.revoke(rid, viewer.id, owner)
            visible = await RunService(db).list(disease_id=did, current_user=viewer)
            with pytest.raises(NotFoundError):
                await access.require_run_read(rid, viewer)
            with pytest.raises(NotFoundError):
                await ExportService(db).export(
                    ExportRequest(resource_type="run", resource_id=rid, format="xlsx"),
                    current_user=viewer,
                )
            assert visible.total == 0
            await db.rollback()
        await engine.dispose()

    run(work())


def test_private_disease_profiles_visibility_version_and_publication(url):
    from radar.core.exceptions.diseases import (
        DiseaseAlreadyExistsError,
        DiseaseNotFoundError,
    )
    from radar.schemas.diseases import (
        DiseaseCreate,
        DiseasePrepare,
        DiseasePublish,
        DiseaseUpdate,
    )
    from radar.schemas.runs import RunCreate
    from radar.services.disease_planner import DiseasePlanner
    from radar.services.diseases import DiseaseService

    async def work():
        engine = create_async_engine(url, hide_parameters=True)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with sessions() as db, db.begin():
                principals = []
                for role in ("researcher", "researcher", "viewer", "admin"):
                    account = User(
                        id=uuid4(),
                        username="profile_" + uuid4().hex,
                        password_hash="fixture-only",
                        role=role,
                    )
                    db.add(account)
                    principals.append(
                        CurrentUser(account.id, account.username, role, uuid4())
                    )
                await db.flush()
                owner, outsider, viewer, admin = principals
                disease_service = DiseaseService(db)
                unique = "Fixture condition " + uuid4().hex
                payload = DiseaseCreate(
                    name="Тестовый профиль",
                    name_en=unique,
                    aliases=[{"name": unique + " alias", "language": "en"}],
                )
                profile = await disease_service.create(payload, current_user=owner)
                assert profile.visibility == "private"
                assert (
                    await disease_service.list(q=unique, current_user=owner)
                ).total == 1
                assert (
                    await disease_service.list(q=unique, current_user=outsider)
                ).total == 0
                for user in (outsider, viewer, admin):
                    with pytest.raises(DiseaseNotFoundError):
                        await disease_service.get_by_id(profile.id, current_user=user)
                with pytest.raises(ForbiddenError):
                    await disease_service.create(payload, current_user=viewer)
                similar = payload.model_copy(
                    update={"name_en": unique.upper().replace(" ", "   ")}
                )
                with pytest.raises(DiseaseAlreadyExistsError):
                    await disease_service.create(similar, current_user=owner)

                prepared = await DiseasePlanner(db, disease_service).prepare(
                    DiseasePrepare(query=unique + " alias", language="en"), owner
                )
                assert prepared.status == "existing"
                assert [match.id for match in prepared.matches] == [profile.id]

                source = Source(
                    id=uuid4(),
                    name=unique,
                    base_url="https://example.test",
                    kind="registry",
                    access_method="import",
                )
                db.add(source)
                await db.flush()
                today = datetime.now(UTC).date()
                run_create = RunCreate(
                    disease_id=profile.id,
                    period_start=today,
                    period_end=today,
                    as_of=today,
                    source_ids=[source.id],
                    countries=["US"],
                    event_kinds=["protocol_published"],
                )
                with pytest.raises(DiseaseNotFoundError):
                    await RunService(db).create(run_create, current_user=outsider)
                accepted = await RunService(db).create(run_create, current_user=owner)
                updated = await disease_service.update(
                    profile.id,
                    DiseaseUpdate(
                        name="Уточнённый профиль", expected_version=profile.version
                    ),
                    current_user=owner,
                )
                assert updated.version == profile.version + 1
                saved_run = await RunService(db).get_by_id(
                    accepted.id, current_user=owner
                )
                assert (
                    saved_run.parameters["disease_dictionary"]["name"] == profile.name
                )
                with pytest.raises(NotFoundError):
                    await disease_service.publish(
                        profile.id,
                        DiseasePublish(expected_version=updated.version),
                        current_user=owner,
                    )
                published = await disease_service.publish(
                    profile.id,
                    DiseasePublish(expected_version=updated.version),
                    current_user=admin,
                )
                assert published.visibility == "shared"
                assert (
                    await disease_service.get_by_id(profile.id, current_user=outsider)
                ).id == profile.id
                await db.rollback()
        finally:
            await engine.dispose()

    run(work())
