import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from radar.db.models import Base

TABLES = {
    "diseases",
    "candidates",
    "candidate_aliases",
    "studies",
    "study_identifiers",
    "cohorts",
    "study_results",
    "events",
    "sources",
    "source_records",
    "evidence_chunks",
    "runs",
    "source_runs",
    "snapshots",
    "dossiers",
    "claims",
    "patents",
    "alternatives",
    "market_scenarios",
    "recommendations",
    "review_history",
    "study_candidates",
    "study_diseases",
    "candidate_diseases",
    "candidate_patents",
    "snapshot_records",
    "event_records",
    "users",
    "auth_sessions",
    "run_permissions",
}


def test_all_tables_share_metadata_and_compile_for_postgresql():
    assert set(Base.metadata.tables) == TABLES
    assert {mapper.local_table.name for mapper in Base.registry.mappers} == TABLES
    for table in Base.metadata.tables.values():
        assert str(CreateTable(table).compile(dialect=postgresql.dialect()))
        for index in table.indexes:
            assert str(CreateIndex(index).compile(dialect=postgresql.dialect()))


@pytest.mark.parametrize(
    ("table_name", "columns"),
    [
        ("study_candidates", ("study_id", "candidate_id", "role")),
        ("study_diseases", ("study_id", "disease_id")),
        ("candidate_diseases", ("candidate_id", "disease_id")),
        ("candidate_patents", ("candidate_id", "patent_id")),
        ("snapshot_records", ("snapshot_id", "source_record_id")),
        ("event_records", ("event_id", "source_record_id")),
        ("run_permissions", ("run_id", "user_id")),
    ],
)
def test_link_primary_keys(table_name, columns):
    table = Base.metadata.tables[table_name]
    assert tuple(table.primary_key.columns.keys()) == columns
    assert "id" not in table.c
    for foreign_key in table.foreign_keys:
        expected = (
            "RESTRICT" if foreign_key.parent.name == "source_record_id" else "CASCADE"
        )
        assert foreign_key.ondelete == expected


def test_foreign_keys_are_indexed():
    for table in Base.metadata.tables.values():
        keys = [table.primary_key, *table.indexes]
        keys.extend(c for c in table.constraints if isinstance(c, UniqueConstraint))
        indexed = {next(iter(key.columns)).name for key in keys if key.columns}
        assert {fk.parent.name for fk in table.foreign_keys} <= indexed


def test_disease_constraints():
    table = Base.metadata.tables["diseases"]
    ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
    index = next(
        item
        for item in table.indexes
        if item.name == "uq_diseases_owner_normalized_name_subtype"
    )
    index_ddl = str(CreateIndex(index).compile(dialect=postgresql.dialect()))
    assert "UNIQUE INDEX" in index_ddl and "NULLS NOT DISTINCT" in index_ddl
    assert "owner_id" in index_ddl and "regexp_replace" in index_ddl
    assert "UUID DEFAULT gen_random_uuid() NOT NULL" in ddl
    assert "JSONB DEFAULT '[]'::jsonb NOT NULL" in ddl
    assert "jsonb_typeof(aliases) = 'array'" in ddl


def test_representative_checks():
    expected = {
        "cohorts": "age_min <= age_max",
        "study_results": "value IS NULL OR unit IS NOT NULL",
        "events": "country IS NOT NULL AND disease_id IS NOT NULL",
        "runs": "period_start <= period_end AND period_end <= as_of",
        "source_records": "content_hash ~ '^[0-9A-Fa-f]{64}$'",
        "claims": "value <> 'null'::jsonb",
    }
    for table_name, expression in expected.items():
        checks = Base.metadata.tables[table_name].constraints
        assert any(
            expression in str(check.sqltext)
            for check in checks
            if isinstance(check, CheckConstraint)
        )


def test_completed_run_requires_a_saved_result():
    table = Base.metadata.tables["runs"]
    ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))
    assert (
        "status <> 'completed' OR (result IS NOT NULL AND result <> 'null'::jsonb)"
        in ddl
    )
