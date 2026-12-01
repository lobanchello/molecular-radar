# Manual imports

Do not commit primary documents, credentials, personal data or proprietary texts. Use a file outside the repository. No automatic scraping of jRCT/PMDA/MHLW/CDE/NMPA/ChiCTR.

Batch format: `{"source_key":"jrct","records":[...]}`. `records` is the exact existing `ImportRecord` DTO: `external_id`, `url`, `content`, optional `title`, `publisher`, `published_at`, `updated_at`, `date_precision`, `raw_payload`. Timestamps use ISO-8601 with timezone; unknown = null. Provide the actual permitted text/excerpt or structured export, never a guessed fact. Use the genuine source record ID and URL; distinguish publication/action/verification dates. A team reference summary is not the primary source. The program does not backdate `fetched_at`. For PDFs, use authorized text extraction/manual transcription and retain original source reference; PDF extraction/OCR is not implemented here.

Validate and import via `uv run python -m scripts.import_source_batch C:\\path\\batch.json [--apply]`, or use admin-only `POST /api/v1/imports` with `source_id` instead of `source_key`.

The returned `record_ids` can be used in a trusted, disease-scoped manifest (outside the repository): `{"DISEASE_UUID":{"jrct":["SOURCE_RECORD_UUID"]}}`. Replace both placeholders with real UUIDs. The collection smoke executor reads this file when `RADAR_MANUAL_MANIFEST` is set in the process environment. No claim of complete search coverage is made by providing a batch; manual sources are marked partial/unavailable.
