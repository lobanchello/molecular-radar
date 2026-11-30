"""Create the initial Radar schema."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "candidates",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("product_type", sa.Text(), nullable=False),
        sa.Column(
            "targets",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("mechanism_of_action", sa.Text(), nullable=True),
        sa.Column("developers", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column(
            "technology",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "btrim(name) <> ''", name=op.f("ck_candidates_name_nonempty")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(targets) = 'array'", name=op.f("ck_candidates_targets_shape")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(technology) = 'object'",
            name=op.f("ck_candidates_technology_shape"),
        ),
        sa.CheckConstraint(
            "product_type IN ('small_molecule', 'biologic', 'cell', 'gene', 'other', 'unknown')",
            name=op.f("ck_candidates_product_type_values"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidates")),
    )
    op.create_index(
        "ix_candidates_lower_name",
        "candidates",
        [sa.literal_column("lower(name)")],
        unique=False,
    )
    op.create_table(
        "diseases",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_en", sa.Text(), nullable=False),
        sa.Column(
            "aliases",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("subtype", sa.Text(), nullable=True),
        sa.Column(
            "search_queries",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("btrim(name) <> ''", name=op.f("ck_diseases_name_nonempty")),
        sa.CheckConstraint(
            "btrim(name_en) <> ''", name=op.f("ck_diseases_name_en_nonempty")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(aliases) = 'array'", name=op.f("ck_diseases_aliases_shape")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(search_queries) = 'object'",
            name=op.f("ck_diseases_search_queries_shape"),
        ),
        sa.CheckConstraint("version > 0", name=op.f("ck_diseases_version_positive")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_diseases")),
        sa.UniqueConstraint(
            "name_en",
            "subtype",
            name=op.f("uq_diseases_name_en_subtype"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_table(
        "snapshots",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("limitations", sa.Text(), nullable=True),
        sa.Column("frozen_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind <> 'reconstructed' OR limitations IS NOT NULL",
            name=op.f("ck_snapshots_reconstruction_limitations"),
        ),
        sa.CheckConstraint(
            "kind IN ('observed', 'reconstructed')",
            name=op.f("ck_snapshots_kind_values"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_snapshots")),
    )
    op.create_table(
        "sources",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("access_method", sa.Text(), nullable=False),
        sa.Column(
            "enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.CheckConstraint(
            "access_method IN ('api', 'import', 'web', 'document')",
            name=op.f("ck_sources_access_method_values"),
        ),
        sa.CheckConstraint("btrim(name) <> ''", name=op.f("ck_sources_name_nonempty")),
        sa.CheckConstraint(
            "kind IN ('registry', 'regulator', 'publication', 'patent', 'market', 'company', 'other')",
            name=op.f("ck_sources_kind_values"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sources")),
        sa.UniqueConstraint("name", name=op.f("uq_sources_name")),
    )
    op.create_table(
        "studies",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("protocol_number", sa.Text(), nullable=True),
        sa.Column("sponsor", sa.Text(), nullable=True),
        sa.Column("phase", sa.Text(), nullable=True),
        sa.Column("phase_tags", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column(
            "design",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("countries", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("completion_date", sa.Date(), nullable=True),
        sa.Column("enrollment", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "jsonb_typeof(design) = 'object'", name=op.f("ck_studies_design_shape")
        ),
        sa.CheckConstraint(
            "phase_tags <@ ARRAY['I', 'II', 'III', 'IV', 'early_I', 'NA']::text[] AND array_position(phase_tags, NULL) IS NULL",
            name=op.f("ck_studies_phase_tags_values"),
        ),
        sa.CheckConstraint(
            "enrollment >= 0", name=op.f("ck_studies_enrollment_nonnegative")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_studies")),
    )
    op.create_index(
        "ix_studies_protocol_sponsor",
        "studies",
        ["protocol_number", "sponsor"],
        unique=False,
    )
    op.create_table(
        "cohorts",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("disease_id", sa.UUID(), nullable=False),
        sa.Column("study_id", sa.UUID(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("age_min", sa.Numeric(), nullable=True),
        sa.Column("age_max", sa.Numeric(), nullable=True),
        sa.Column("disease_form", sa.Text(), nullable=True),
        sa.Column("prior_therapy", sa.Text(), nullable=True),
        sa.Column(
            "biomarkers",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "criteria",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.CheckConstraint(
            "(kind = 'study' AND study_id IS NOT NULL) OR (kind = 'russian_target' AND study_id IS NULL)",
            name=op.f("ck_cohorts_study_kind"),
        ),
        sa.CheckConstraint("btrim(name) <> ''", name=op.f("ck_cohorts_name_nonempty")),
        sa.CheckConstraint(
            "jsonb_typeof(biomarkers) = 'array'",
            name=op.f("ck_cohorts_biomarkers_shape"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(criteria) = 'object'", name=op.f("ck_cohorts_criteria_shape")
        ),
        sa.CheckConstraint(
            "kind IN ('study', 'russian_target')", name=op.f("ck_cohorts_kind_values")
        ),
        sa.CheckConstraint("age_max >= 0", name=op.f("ck_cohorts_age_max_nonnegative")),
        sa.CheckConstraint("age_min <= age_max", name=op.f("ck_cohorts_age_range")),
        sa.CheckConstraint("age_min >= 0", name=op.f("ck_cohorts_age_min_nonnegative")),
        sa.ForeignKeyConstraint(
            ["disease_id"],
            ["diseases.id"],
            name=op.f("fk_cohorts_disease_id_diseases"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["study_id"],
            ["studies.id"],
            name=op.f("fk_cohorts_study_id_studies"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cohorts")),
    )
    op.create_index(
        op.f("ix_cohorts_disease_id"), "cohorts", ["disease_id"], unique=False
    )
    op.create_index(op.f("ix_cohorts_study_id"), "cohorts", ["study_id"], unique=False)
    op.create_table(
        "events",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("candidate_id", sa.UUID(), nullable=False),
        sa.Column("study_id", sa.UUID(), nullable=True),
        sa.Column("disease_id", sa.UUID(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("event_date", sa.Date(), nullable=True),
        sa.Column("date_precision", sa.Text(), nullable=False),
        sa.Column("publication_date", sa.Date(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column(
            "signal", sa.Text(), server_default=sa.text("'unknown'"), nullable=False
        ),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "date_precision IN ('day', 'month', 'year', 'unknown')",
            name=op.f("ck_events_date_precision_values"),
        ),
        sa.CheckConstraint(
            "kind IN ('protocol_published', 'recruitment_started', 'first_human_data', 'target_study_started', 'interim_results', 'final_results', 'suspended', 'terminated', 'application_submitted', 'application_accepted', 'approved', 'indication_added', 'rejected', 'withdrawn', 'administrative_update')",
            name=op.f("ck_events_kind_values"),
        ),
        sa.CheckConstraint(
            "kind NOT IN ('application_submitted', 'application_accepted', 'approved', 'indication_added', 'rejected', 'withdrawn') OR (country IS NOT NULL AND disease_id IS NOT NULL)",
            name=op.f("ck_events_registration_context"),
        ),
        sa.CheckConstraint(
            "kind NOT IN ('protocol_published', 'recruitment_started', 'first_human_data', 'target_study_started', 'interim_results', 'final_results', 'suspended', 'terminated') OR study_id IS NOT NULL",
            name=op.f("ck_events_clinical_context"),
        ),
        sa.CheckConstraint(
            "signal IN ('positive', 'negative', 'neutral', 'unknown')",
            name=op.f("ck_events_signal_values"),
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_events_candidate_id_candidates"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["disease_id"],
            ["diseases.id"],
            name=op.f("fk_events_disease_id_diseases"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["study_id"],
            ["studies.id"],
            name=op.f("fk_events_study_id_studies"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_events")),
        sa.UniqueConstraint("fingerprint", name=op.f("uq_events_fingerprint")),
    )
    op.create_index(
        "ix_events_candidate_date",
        "events",
        ["candidate_id", "event_date"],
        unique=False,
    )
    op.create_index(
        "ix_events_date_kind", "events", ["event_date", "kind"], unique=False
    )
    op.create_index(
        op.f("ix_events_disease_id"), "events", ["disease_id"], unique=False
    )
    op.create_index(op.f("ix_events_study_id"), "events", ["study_id"], unique=False)
    op.create_table(
        "runs",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("snapshot_id", sa.UUID(), nullable=True),
        sa.Column("disease_id", sa.UUID(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column(
            "parameters",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "versions",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.Text(), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "errors",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "statistics",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "result",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.CheckConstraint(
            "jsonb_typeof(errors) = 'array'", name=op.f("ck_runs_errors_shape")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(parameters) = 'object'", name=op.f("ck_runs_parameters_shape")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(statistics) = 'object'", name=op.f("ck_runs_statistics_shape")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(versions) = 'object'", name=op.f("ck_runs_versions_shape")
        ),
        sa.CheckConstraint(
            "status <> 'completed' OR (result IS NOT NULL AND result <> 'null'::jsonb)",
            name=op.f("ck_runs_completed_result_required"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'partial', 'failed')",
            name=op.f("ck_runs_status_values"),
        ),
        sa.CheckConstraint(
            "finished_at >= started_at", name=op.f("ck_runs_time_order")
        ),
        sa.CheckConstraint(
            "period_start <= period_end AND period_end <= as_of",
            name=op.f("ck_runs_period_order"),
        ),
        sa.ForeignKeyConstraint(
            ["disease_id"],
            ["diseases.id"],
            name=op.f("fk_runs_disease_id_diseases"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["snapshots.id"],
            name=op.f("fk_runs_snapshot_id_snapshots"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runs")),
    )
    op.create_index(op.f("ix_runs_disease_id"), "runs", ["disease_id"], unique=False)
    op.create_index(op.f("ix_runs_snapshot_id"), "runs", ["snapshot_id"], unique=False)
    op.create_table(
        "source_records",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("publisher", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "raw_payload",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("artifact_path", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column(
            "date_precision",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "content_hash ~ '^[0-9A-Fa-f]{64}$'",
            name=op.f("ck_source_records_content_hash_hex"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(date_precision) = 'object'",
            name=op.f("ck_source_records_date_precision_shape"),
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_source_records_source_id_sources"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_records")),
        sa.UniqueConstraint(
            "source_id",
            "external_id",
            "content_hash",
            name=op.f("uq_source_records_source_id_external_id_content_hash"),
        ),
    )
    op.create_table(
        "study_candidates",
        sa.Column("study_id", sa.UUID(), nullable=False),
        sa.Column("candidate_id", sa.UUID(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "role IN ('investigational', 'comparator', 'background')",
            name=op.f("ck_study_candidates_role_values"),
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_study_candidates_candidate_id_candidates"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["study_id"],
            ["studies.id"],
            name=op.f("fk_study_candidates_study_id_studies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "study_id", "candidate_id", "role", name=op.f("pk_study_candidates")
        ),
    )
    op.create_index(
        op.f("ix_study_candidates_candidate_id"),
        "study_candidates",
        ["candidate_id"],
        unique=False,
    )
    op.create_table(
        "study_diseases",
        sa.Column("study_id", sa.UUID(), nullable=False),
        sa.Column("disease_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["disease_id"],
            ["diseases.id"],
            name=op.f("fk_study_diseases_disease_id_diseases"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["study_id"],
            ["studies.id"],
            name=op.f("fk_study_diseases_study_id_studies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "study_id", "disease_id", name=op.f("pk_study_diseases")
        ),
    )
    op.create_index(
        op.f("ix_study_diseases_disease_id"),
        "study_diseases",
        ["disease_id"],
        unique=False,
    )
    op.create_table(
        "alternatives",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("cohort_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("regimen", sa.Text(), nullable=True),
        sa.Column(
            "registration",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("guideline_status", sa.Text(), nullable=True),
        sa.Column("access", sa.Text(), nullable=True),
        sa.Column("price", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("currency", sa.Text(), nullable=True),
        sa.Column("package", sa.Text(), nullable=True),
        sa.Column("price_date", sa.Date(), nullable=True),
        sa.Column("source_record_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "btrim(name) <> ''", name=op.f("ck_alternatives_name_nonempty")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(registration) = 'object'",
            name=op.f("ck_alternatives_registration_shape"),
        ),
        sa.CheckConstraint(
            "price >= 0", name=op.f("ck_alternatives_price_nonnegative")
        ),
        sa.CheckConstraint(
            "price IS NULL OR (currency IS NOT NULL AND package IS NOT NULL AND price_date IS NOT NULL)",
            name=op.f("ck_alternatives_price_details"),
        ),
        sa.ForeignKeyConstraint(
            ["cohort_id"],
            ["cohorts.id"],
            name=op.f("fk_alternatives_cohort_id_cohorts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_alternatives_source_record_id_source_records"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alternatives")),
    )
    op.create_index(
        op.f("ix_alternatives_cohort_id"), "alternatives", ["cohort_id"], unique=False
    )
    op.create_index(
        op.f("ix_alternatives_source_record_id"),
        "alternatives",
        ["source_record_id"],
        unique=False,
    )
    op.create_table(
        "candidate_aliases",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("candidate_id", sa.UUID(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.Column("normalized_alias", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=True),
        sa.Column("source_record_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "btrim(alias) <> ''", name=op.f("ck_candidate_aliases_alias_nonempty")
        ),
        sa.CheckConstraint(
            "btrim(normalized_alias) <> ''",
            name=op.f("ck_candidate_aliases_normalized_alias_nonempty"),
        ),
        sa.CheckConstraint(
            "kind IN ('inn', 'code', 'trade', 'synonym', 'other')",
            name=op.f("ck_candidate_aliases_kind_values"),
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_candidate_aliases_candidate_id_candidates"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_candidate_aliases_source_record_id_source_records"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidate_aliases")),
        sa.UniqueConstraint(
            "candidate_id",
            "normalized_alias",
            "kind",
            name=op.f("uq_candidate_aliases_candidate_id_normalized_alias_kind"),
        ),
    )
    op.create_index(
        "ix_candidate_aliases_normalized_alias",
        "candidate_aliases",
        ["normalized_alias"],
        unique=False,
    )
    op.create_index(
        op.f("ix_candidate_aliases_source_record_id"),
        "candidate_aliases",
        ["source_record_id"],
        unique=False,
    )
    op.create_table(
        "candidate_diseases",
        sa.Column("candidate_id", sa.UUID(), nullable=False),
        sa.Column("disease_id", sa.UUID(), nullable=False),
        sa.Column("source_record_id", sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_candidate_diseases_candidate_id_candidates"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["disease_id"],
            ["diseases.id"],
            name=op.f("fk_candidate_diseases_disease_id_diseases"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_candidate_diseases_source_record_id_source_records"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "candidate_id", "disease_id", name=op.f("pk_candidate_diseases")
        ),
    )
    op.create_index(
        op.f("ix_candidate_diseases_disease_id"),
        "candidate_diseases",
        ["disease_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_candidate_diseases_source_record_id"),
        "candidate_diseases",
        ["source_record_id"],
        unique=False,
    )
    op.create_table(
        "dossiers",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("candidate_id", sa.UUID(), nullable=False),
        sa.Column("disease_id", sa.UUID(), nullable=False),
        sa.Column("cohort_id", sa.UUID(), nullable=True),
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "status", sa.Text(), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column(
            "content",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reviewed_by", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "jsonb_typeof(content) = 'object'", name=op.f("ck_dossiers_content_shape")
        ),
        sa.CheckConstraint(
            "status = 'draft' OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name=op.f("ck_dossiers_review_details"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'reviewed', 'published')",
            name=op.f("ck_dossiers_status_values"),
        ),
        sa.CheckConstraint("version > 0", name=op.f("ck_dossiers_version_positive")),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_dossiers_candidate_id_candidates"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["cohort_id"],
            ["cohorts.id"],
            name=op.f("fk_dossiers_cohort_id_cohorts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["disease_id"],
            ["diseases.id"],
            name=op.f("fk_dossiers_disease_id_diseases"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["snapshots.id"],
            name=op.f("fk_dossiers_snapshot_id_snapshots"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dossiers")),
        sa.UniqueConstraint(
            "candidate_id",
            "disease_id",
            "snapshot_id",
            "version",
            name=op.f("uq_dossiers_candidate_id_disease_id_snapshot_id_version"),
        ),
    )
    op.create_index(
        op.f("ix_dossiers_cohort_id"), "dossiers", ["cohort_id"], unique=False
    )
    op.create_index(
        op.f("ix_dossiers_disease_id"), "dossiers", ["disease_id"], unique=False
    )
    op.create_index(
        op.f("ix_dossiers_snapshot_id"), "dossiers", ["snapshot_id"], unique=False
    )
    op.create_table(
        "event_records",
        sa.Column("event_id", sa.UUID(), nullable=False),
        sa.Column("source_record_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name=op.f("fk_event_records_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_event_records_source_record_id_source_records"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "event_id", "source_record_id", name=op.f("pk_event_records")
        ),
    )
    op.create_index(
        op.f("ix_event_records_source_record_id"),
        "event_records",
        ["source_record_id"],
        unique=False,
    )
    op.create_table(
        "patents",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("number", sa.Text(), nullable=False),
        sa.Column("family", sa.Text(), nullable=True),
        sa.Column("territory", sa.Text(), nullable=False),
        sa.Column("holder", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("filed_on", sa.Date(), nullable=True),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scope", sa.Text(), nullable=True),
        sa.Column("source_record_id", sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_patents_source_record_id_source_records"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_patents")),
        sa.UniqueConstraint(
            "territory", "number", name=op.f("uq_patents_territory_number")
        ),
    )
    op.create_index(
        op.f("ix_patents_source_record_id"),
        "patents",
        ["source_record_id"],
        unique=False,
    )
    op.create_table(
        "snapshot_records",
        sa.Column("snapshot_id", sa.UUID(), nullable=False),
        sa.Column("source_record_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["snapshots.id"],
            name=op.f("fk_snapshot_records_snapshot_id_snapshots"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_snapshot_records_source_record_id_source_records"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "snapshot_id", "source_record_id", name=op.f("pk_snapshot_records")
        ),
    )
    op.create_index(
        op.f("ix_snapshot_records_source_record_id"),
        "snapshot_records",
        ["source_record_id"],
        unique=False,
    )
    op.create_table(
        "source_runs",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "records_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "jsonb_typeof(details) = 'object'",
            name=op.f("ck_source_runs_details_shape"),
        ),
        sa.CheckConstraint(
            "method IN ('api', 'import', 'web', 'document')",
            name=op.f("ck_source_runs_method_values"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'partial', 'failed', 'unavailable')",
            name=op.f("ck_source_runs_status_values"),
        ),
        sa.CheckConstraint(
            "finished_at >= started_at", name=op.f("ck_source_runs_time_order")
        ),
        sa.CheckConstraint(
            "records_count >= 0", name=op.f("ck_source_runs_records_count_nonnegative")
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["runs.id"],
            name=op.f("fk_source_runs_run_id_runs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_source_runs_source_id_sources"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_runs")),
        sa.UniqueConstraint(
            "run_id", "source_id", name=op.f("uq_source_runs_run_id_source_id")
        ),
    )
    op.create_index(
        op.f("ix_source_runs_source_id"), "source_runs", ["source_id"], unique=False
    )
    op.create_table(
        "study_identifiers",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("study_id", sa.UUID(), nullable=False),
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("source_record_id", sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_study_identifiers_source_id_sources"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_study_identifiers_source_record_id_source_records"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["study_id"],
            ["studies.id"],
            name=op.f("fk_study_identifiers_study_id_studies"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_study_identifiers")),
        sa.UniqueConstraint(
            "source_id",
            "external_id",
            name=op.f("uq_study_identifiers_source_id_external_id"),
        ),
    )
    op.create_index(
        op.f("ix_study_identifiers_source_record_id"),
        "study_identifiers",
        ["source_record_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_study_identifiers_study_id"),
        "study_identifiers",
        ["study_id"],
        unique=False,
    )
    op.create_table(
        "study_results",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("study_id", sa.UUID(), nullable=False),
        sa.Column("cohort_id", sa.UUID(), nullable=True),
        sa.Column("source_record_id", sa.UUID(), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("endpoint_type", sa.Text(), nullable=False),
        sa.Column("followup", sa.Text(), nullable=True),
        sa.Column("arm", sa.Text(), nullable=False),
        sa.Column("sample_size", sa.Integer(), nullable=True),
        sa.Column("value", sa.Numeric(), nullable=True),
        sa.Column("unit", sa.Text(), nullable=True),
        sa.Column(
            "statistics",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.CheckConstraint(
            "endpoint_type IN ('primary', 'secondary', 'safety', 'other')",
            name=op.f("ck_study_results_endpoint_type_values"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(statistics) = 'object'",
            name=op.f("ck_study_results_statistics_shape"),
        ),
        sa.CheckConstraint(
            "sample_size >= 0", name=op.f("ck_study_results_sample_size_nonnegative")
        ),
        sa.CheckConstraint(
            "value IS NULL OR unit IS NOT NULL",
            name=op.f("ck_study_results_value_unit"),
        ),
        sa.ForeignKeyConstraint(
            ["cohort_id"],
            ["cohorts.id"],
            name=op.f("fk_study_results_cohort_id_cohorts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_study_results_source_record_id_source_records"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["study_id"],
            ["studies.id"],
            name=op.f("fk_study_results_study_id_studies"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_study_results")),
    )
    op.create_index(
        op.f("ix_study_results_cohort_id"), "study_results", ["cohort_id"], unique=False
    )
    op.create_index(
        op.f("ix_study_results_source_record_id"),
        "study_results",
        ["source_record_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_study_results_study_id"), "study_results", ["study_id"], unique=False
    )
    op.create_table(
        "candidate_patents",
        sa.Column("candidate_id", sa.UUID(), nullable=False),
        sa.Column("patent_id", sa.UUID(), nullable=False),
        sa.Column("relevance", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_candidate_patents_candidate_id_candidates"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["patent_id"],
            ["patents.id"],
            name=op.f("fk_candidate_patents_patent_id_patents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "candidate_id", "patent_id", name=op.f("pk_candidate_patents")
        ),
    )
    op.create_index(
        op.f("ix_candidate_patents_patent_id"),
        "candidate_patents",
        ["patent_id"],
        unique=False,
    )
    op.create_table(
        "claims",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("dossier_id", sa.UUID(), nullable=False),
        sa.Column("field_path", sa.Text(), nullable=False),
        sa.Column(
            "value",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("source_record_id", sa.UUID(), nullable=True),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column(
            "status", sa.Text(), server_default=sa.text("'unverified'"), nullable=False
        ),
        sa.Column("reviewed_by", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "extraction_meta",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.CheckConstraint(
            "jsonb_typeof(extraction_meta) = 'object'",
            name=op.f("ck_claims_extraction_meta_shape"),
        ),
        sa.CheckConstraint(
            "status <> 'verified' OR (value IS NOT NULL AND value <> 'null'::jsonb AND source_record_id IS NOT NULL AND excerpt IS NOT NULL AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name=op.f("ck_claims_verified_evidence"),
        ),
        sa.CheckConstraint(
            "status IN ('unverified', 'verified', 'not_found', 'conflicting', 'not_applicable', 'assumption')",
            name=op.f("ck_claims_status_values"),
        ),
        sa.ForeignKeyConstraint(
            ["dossier_id"],
            ["dossiers.id"],
            name=op.f("fk_claims_dossier_id_dossiers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_claims_source_record_id_source_records"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_claims")),
    )
    op.create_index(
        op.f("ix_claims_dossier_id"), "claims", ["dossier_id"], unique=False
    )
    op.create_index(
        op.f("ix_claims_source_record_id"), "claims", ["source_record_id"], unique=False
    )
    op.create_table(
        "market_scenarios",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("dossier_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "inputs",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("formula_version", sa.Text(), nullable=False),
        sa.Column(
            "results",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "jsonb_typeof(inputs) = 'object'",
            name=op.f("ck_market_scenarios_inputs_shape"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(results) = 'object'",
            name=op.f("ck_market_scenarios_results_shape"),
        ),
        sa.CheckConstraint(
            "kind IN ('low', 'base', 'high')",
            name=op.f("ck_market_scenarios_kind_values"),
        ),
        sa.CheckConstraint(
            "version > 0", name=op.f("ck_market_scenarios_version_positive")
        ),
        sa.ForeignKeyConstraint(
            ["dossier_id"],
            ["dossiers.id"],
            name=op.f("fk_market_scenarios_dossier_id_dossiers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_market_scenarios")),
        sa.UniqueConstraint(
            "dossier_id",
            "kind",
            "version",
            name=op.f("uq_market_scenarios_dossier_id_kind_version"),
        ),
    )
    op.create_table(
        "review_history",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("dossier_id", sa.UUID(), nullable=True),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.UUID(), nullable=False),
        sa.Column("operation", sa.Text(), nullable=False),
        sa.Column(
            "before",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "after",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "jsonb_typeof(after) = 'object'", name=op.f("ck_review_history_after_shape")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(before) = 'object'",
            name=op.f("ck_review_history_before_shape"),
        ),
        sa.CheckConstraint(
            "operation IN ('edit', 'verify', 'merge', 'unmerge', 'reject')",
            name=op.f("ck_review_history_operation_values"),
        ),
        sa.ForeignKeyConstraint(
            ["dossier_id"],
            ["dossiers.id"],
            name=op.f("fk_review_history_dossier_id_dossiers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_history")),
    )
    op.create_index(
        op.f("ix_review_history_dossier_id"),
        "review_history",
        ["dossier_id"],
        unique=False,
    )
    op.create_table(
        "recommendations",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("dossier_id", sa.UUID(), nullable=False),
        sa.Column("market_scenario_id", sa.UUID(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column(
            "rationale",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("main_risk", sa.Text(), nullable=False),
        sa.Column("reconsider_if", sa.Text(), nullable=False),
        sa.Column(
            "conditional", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('develop', 'license', 'manufacture', 'monitor', 'deprioritize')",
            name=op.f("ck_recommendations_action_values"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(rationale) = 'object'",
            name=op.f("ck_recommendations_rationale_shape"),
        ),
        sa.ForeignKeyConstraint(
            ["dossier_id"],
            ["dossiers.id"],
            name=op.f("fk_recommendations_dossier_id_dossiers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["market_scenario_id"],
            ["market_scenarios.id"],
            name=op.f("fk_recommendations_market_scenario_id_market_scenarios"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recommendations")),
    )
    op.create_index(
        op.f("ix_recommendations_dossier_id"),
        "recommendations",
        ["dossier_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_recommendations_market_scenario_id"),
        "recommendations",
        ["market_scenario_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_recommendations_market_scenario_id"), table_name="recommendations"
    )
    op.drop_index(op.f("ix_recommendations_dossier_id"), table_name="recommendations")
    op.drop_table("recommendations")
    op.drop_index(op.f("ix_review_history_dossier_id"), table_name="review_history")
    op.drop_table("review_history")
    op.drop_table("market_scenarios")
    op.drop_index(op.f("ix_claims_source_record_id"), table_name="claims")
    op.drop_index(op.f("ix_claims_dossier_id"), table_name="claims")
    op.drop_table("claims")
    op.drop_index(
        op.f("ix_candidate_patents_patent_id"), table_name="candidate_patents"
    )
    op.drop_table("candidate_patents")
    op.drop_index(op.f("ix_study_results_study_id"), table_name="study_results")
    op.drop_index(op.f("ix_study_results_source_record_id"), table_name="study_results")
    op.drop_index(op.f("ix_study_results_cohort_id"), table_name="study_results")
    op.drop_table("study_results")
    op.drop_index(op.f("ix_study_identifiers_study_id"), table_name="study_identifiers")
    op.drop_index(
        op.f("ix_study_identifiers_source_record_id"), table_name="study_identifiers"
    )
    op.drop_table("study_identifiers")
    op.drop_index(op.f("ix_source_runs_source_id"), table_name="source_runs")
    op.drop_table("source_runs")
    op.drop_index(
        op.f("ix_snapshot_records_source_record_id"), table_name="snapshot_records"
    )
    op.drop_table("snapshot_records")
    op.drop_index(op.f("ix_patents_source_record_id"), table_name="patents")
    op.drop_table("patents")
    op.drop_index(op.f("ix_event_records_source_record_id"), table_name="event_records")
    op.drop_table("event_records")
    op.drop_index(op.f("ix_dossiers_snapshot_id"), table_name="dossiers")
    op.drop_index(op.f("ix_dossiers_disease_id"), table_name="dossiers")
    op.drop_index(op.f("ix_dossiers_cohort_id"), table_name="dossiers")
    op.drop_table("dossiers")
    op.drop_index(
        op.f("ix_candidate_diseases_source_record_id"), table_name="candidate_diseases"
    )
    op.drop_index(
        op.f("ix_candidate_diseases_disease_id"), table_name="candidate_diseases"
    )
    op.drop_table("candidate_diseases")
    op.drop_index(
        op.f("ix_candidate_aliases_source_record_id"), table_name="candidate_aliases"
    )
    op.drop_index(
        "ix_candidate_aliases_normalized_alias", table_name="candidate_aliases"
    )
    op.drop_table("candidate_aliases")
    op.drop_index(op.f("ix_alternatives_source_record_id"), table_name="alternatives")
    op.drop_index(op.f("ix_alternatives_cohort_id"), table_name="alternatives")
    op.drop_table("alternatives")
    op.drop_index(op.f("ix_study_diseases_disease_id"), table_name="study_diseases")
    op.drop_table("study_diseases")
    op.drop_index(
        op.f("ix_study_candidates_candidate_id"), table_name="study_candidates"
    )
    op.drop_table("study_candidates")
    op.drop_table("source_records")
    op.drop_index(op.f("ix_runs_snapshot_id"), table_name="runs")
    op.drop_index(op.f("ix_runs_disease_id"), table_name="runs")
    op.drop_table("runs")
    op.drop_index(op.f("ix_events_study_id"), table_name="events")
    op.drop_index(op.f("ix_events_disease_id"), table_name="events")
    op.drop_index("ix_events_date_kind", table_name="events")
    op.drop_index("ix_events_candidate_date", table_name="events")
    op.drop_table("events")
    op.drop_index(op.f("ix_cohorts_study_id"), table_name="cohorts")
    op.drop_index(op.f("ix_cohorts_disease_id"), table_name="cohorts")
    op.drop_table("cohorts")
    op.drop_index("ix_studies_protocol_sponsor", table_name="studies")
    op.drop_table("studies")
    op.drop_table("sources")
    op.drop_table("snapshots")
    op.drop_table("diseases")
    op.drop_index("ix_candidates_lower_name", table_name="candidates")
    op.drop_table("candidates")
