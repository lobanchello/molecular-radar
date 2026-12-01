import asyncio
import os
import sys
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from radar.db.models import (
    Candidate,
    CandidateAlias,
    Disease,
    Source,
    Study,
    StudyResult,
)
from radar.repositories.candidates import CandidateRepository
from radar.repositories.diseases import DiseaseRepository
from radar.repositories.source_records import SourceRecordRepository
from radar.repositories.studies import StudyRepository


@pytest.fixture
def clinical_database_url() -> str:
    url = os.environ.get("RADAR_CLINICAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set RADAR_CLINICAL_TEST_DATABASE_URL to a migrated test database.")
    return url


def test_clinical_repositories_with_postgresql(clinical_database_url: str) -> None:
    asyncio.run(
        _exercise_clinical_repositories(clinical_database_url),
        loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
    )


def test_disease_version_conflict_with_postgresql(clinical_database_url: str) -> None:
    asyncio.run(
        _exercise_disease_version_conflict(clinical_database_url),
        loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
    )


async def _exercise_disease_version_conflict(url: str) -> None:
    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    disease_id = uuid4()
    name = f"Fixture disease {disease_id}"

    try:
        async with sessions.begin() as session:
            await DiseaseRepository(session).add(
                Disease(id=disease_id, name=name, name_en=name)
            )

        async with sessions() as stale_session:
            stale_repository = DiseaseRepository(stale_session)
            original = await stale_repository.get_by_id(disease_id)
            assert original is not None
            expected_version = original.version

            async with sessions.begin() as fresh_session:
                winner = await DiseaseRepository(fresh_session).update(
                    disease_id,
                    expected_version,
                    {
                        "related_terms": [
                            {
                                "name": "Fixture term",
                                "kind": "other",
                                "relation": "associated",
                            }
                        ]
                    },
                )
                assert winner is not None and winner.version == expected_version + 1

            assert (
                await stale_repository.update(
                    disease_id, expected_version, {"related_terms": []}
                )
                is None
            )
            await stale_session.refresh(original)
            assert original.version == winner.version
            assert original.related_terms == winner.related_terms
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(Disease).where(Disease.id == disease_id))
        await engine.dispose()


async def _exercise_clinical_repositories(url: str) -> None:
    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    suffix = uuid4().hex
    old_time = datetime(2025, 1, 1, tzinfo=UTC)
    new_time = datetime(2025, 1, 2, tzinfo=UTC)

    try:
        async with sessions() as session:
            diseases = DiseaseRepository(session)
            candidates = CandidateRepository(session)
            studies = StudyRepository(session)
            records = SourceRecordRepository(session)

            disease = await diseases.add(
                Disease(
                    name=f"Fixture disease {suffix}",
                    name_en=f"Fixture disease {suffix}",
                    aliases=[{"name": f"legacy alias {suffix}", "language": "en"}],
                )
            )
            disease_id = disease.id
            assert disease.related_terms == []
            terms = [
                {"name": "Fixture term", "kind": "other", "relation": "associated"}
            ]
            updated_disease = await diseases.update(
                disease_id, expected_version=1, values={"related_terms": terms}
            )
            assert updated_disease is not None
            assert (updated_disease.version, updated_disease.related_terms) == (
                2,
                terms,
            )
            assert await diseases.update(disease_id, 1, {"related_terms": []}) is None
            found_diseases, count = await diseases.list(q=f"legacy alias {suffix}")
            assert count == 1 and [item.id for item in found_diseases] == [disease_id]

            candidate = await candidates.add(
                Candidate(name=f"Fixture candidate {suffix}", product_type="other")
            )
            candidate_id = candidate.id
            assert candidate.products == candidate.classification_codes == []
            assert await candidates.get_for_update(candidate_id) is candidate
            products = [
                {"key": "form-a", "name": "Form A"},
                {"key": "form-b", "name": "Form B"},
            ]
            codes = [
                {"system": "Fixture", "code": "A", "product_key": "form-a"},
                {"system": "Fixture", "code": "B", "product_key": "form-b"},
            ]
            await candidates.update(
                candidate_id, {"products": products, "classification_codes": codes}
            )
            for kind in ("local_name", "transliteration"):
                await candidates.add_alias(
                    CandidateAlias(
                        candidate_id=candidate_id,
                        alias=suffix,
                        normalized_alias=suffix,
                        kind=kind,
                    )
                )
            assert [item.id for item in await candidates.find_by_alias(suffix)] == [
                candidate_id
            ]
            candidate_detail = await candidates.get_with_details(candidate_id)
            assert candidate_detail is not None
            assert (
                candidate_detail.products,
                candidate_detail.classification_codes,
            ) == (products, codes)

            source = Source(
                name=f"Fixture registry {suffix}",
                base_url="https://example.test",
                kind="registry",
                access_method="api",
            )
            session.add(source)
            await session.flush()
            source_id = source.id
            record_data = {
                "source_id": source_id,
                "external_id": suffix,
                "url": source.base_url,
            }
            later, _ = await records.insert_if_absent(
                {
                    **record_data,
                    "fetched_at": new_time,
                    "content_hash": "b" * 64,
                    "content": "new",
                }
            )
            earlier, _ = await records.insert_if_absent(
                {
                    **record_data,
                    "fetched_at": old_time,
                    "content_hash": "a" * 64,
                    "content": "old",
                }
            )
            assert await records.list_versions(source_id, suffix) == [earlier, later]
            assert await records.list_as_of(old_time, [source_id]) == [earlier]
            assert earlier.content == "old"

            study = await studies.add(Study(design={"legacy_key": {"keep": True}}))
            study_id = study.id
            assert await studies.get_for_update(study_id) is study
            design = {
                **study.design,
                "interventions": [
                    {"candidate_id": str(candidate_id), "role": "unknown"}
                ],
                "endpoints": [{"key": "fixture-endpoint", "name": "Fixture endpoint"}],
            }
            updated_study = await studies.update(study_id, {"design": design})
            assert updated_study is not None and updated_study.design == design
            await studies.link_candidate(study_id, candidate_id, "unknown")
            await studies.link_candidate(study_id, candidate_id, "unknown")
            await studies.link_candidate(study_id, candidate_id, "background")
            assert [
                link.role for link in await studies.list_candidate_links(study_id)
            ] == ["background", "unknown"]
            assert await studies.unlink_candidate(study_id, candidate_id, "unknown")
            assert not await studies.unlink_candidate(study_id, candidate_id, "unknown")
            assert [
                link.role for link in await studies.list_candidate_links(study_id)
            ] == ["background"]
            result = await studies.add_result(
                StudyResult(
                    study_id=study_id,
                    source_record_id=earlier.id,
                    endpoint="Fixture endpoint",
                    endpoint_type="exploratory",
                    endpoint_key="fixture-endpoint",
                    arm="Fixture arm",
                    published_at=new_time,
                )
            )
            assert (await studies.list_results(study_id)) == [result]
            stored_result = await studies.get_result(result.id)
            assert stored_result is not None
            assert (stored_result.endpoint_key, stored_result.published_at) == (
                "fixture-endpoint",
                new_time,
            )
            assert (await studies.get_with_details(study_id)).results == [result]
            assert await candidates.get_by_id(candidate_id) is candidate
            assert await records.get_by_id(earlier.id) is earlier
            await session.rollback()

        async with sessions() as session:
            assert await DiseaseRepository(session).get_by_id(disease_id) is None
            assert await CandidateRepository(session).get_by_id(candidate_id) is None
            assert await StudyRepository(session).get_by_id(study_id) is None
            assert (
                await SourceRecordRepository(session).list_versions(source_id, suffix)
                == []
            )
    finally:
        await engine.dispose()
