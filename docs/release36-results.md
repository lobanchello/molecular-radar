# Radar 3.6 — результаты, доказательства и удобство

Base: feat/radar-3.5-ux (f36373c4).

## Changes
- Distinguish run identifiers, research period, cutoff, created timestamp, and dossier revision. Existing schema already scopes dossier revisions to (run_id, candidate_id).
- Preliminary research uses scoped frozen structured study records and event evidence. Snapshot membership is checked in one query. A numeric outcome does not prove efficacy; negative signals and conflicting evidence are treated separately. Explicit expert conflict overrides preliminary rules. Commercial options still require verified market/legal/technical basis, and missing scenarios never prevent a scientific assessment.
- New and revised recommendations use rule version 3.6.0; earlier recommendations remain stored. Existing drafts can be revised through the existing UI.
- Preserve partial run status, separately store result_coverage source and section counts. No reduction of evidence validation or manufactured completeness.
- Compare records using release identity and dates, summarize counts and per-candidate event differences. Different periods or incomplete sources are not proof that an event was added to or removed from the real world.
- Retain audit, review API and history; hide the review entry from primary navigation. Label claim changes.
- Bound waiting for HTTP response headers and browser refresh lock. No retry of mutating HTTP requests is added.
- No migration, economic calculator change, or change to auth policy.

## Verification to run
- Backend pytest, including test_release36_preliminary.py and test_pipeline_postgresql.py (dedicated migrated database).
- Frontend build and browser E2E; manual verification with two live independent releases, older dossier revision, same and different periods, restricted accounts, and mobile browsers.
- Compare real-world recall only on a fixed independently labeled benchmark. Live source availability, provider quota, and schema validity still constrain coverage. No claim of higher recall based solely on UI changes.

## Remaining
- Verify live source adapters and quality against independently reviewed labeled data; validate all date-field semantics and any residual provider failures.
- Full recommendation and study-level diff across snapshots, broader load testing, richer audit UI.
- Existing releases are immutable; recomputation of preliminary assessment requires an explicit new revision.


## Follow-up: research outcomes and geography

- Separate research outcome from the legacy run lifecycle. Empty/incomplete searches, zero grounded analytical conclusions, and useful limited releases have distinct labels; historical snapshots are not modified.
- Final status derives from structured source coverage, discovery state and candidate analysis state rather than matching words in limitation strings.
- Save event exclusion counts and bounded local discovery progress. When no candidates are ranked, inspect up to six already collected disease-relevant unstructured documents with exact evidence validation, preferring recent records. This does not bypass search or LLM quotas.
- Auto-select international API sources and national API sources for selected countries; live retry removes national sources outside the selected geography. Exact replay preserves the old source set. Russia remains a separate commercial context.
- ClinicalTrials.gov uses LocationCountry advanced filter for US/JP/CN selections; gap search domains are bounded. PubMed remains international; unknown or multi-country observations are still identified as such and require contextual interpretation.
- All changes use existing JSON statistics; no migration or modification of earlier records.
- Live collection and recall remain dependent on provider quota, relevant publications, jurisdiction and date evidence. A zero result is not proof of no events in the world.


## Analyst validation follow-up

- Keep source UUIDs in structured references rather than requiring them in prose.
- Recognize exact measurement/unit pairs in complete quoted registry outcome JSON objects. Only matching measurement groups and original units; no conversion, truncated JSON repair or relaxation of verbatim source checks.
- Allow a single grounded retry for an empty clinical answer when the packet contains posted result/safety fields.
- Persist per-candidate section validation counts and rejection categories in run statistics.
- Live provider quotas and actual answer quality require a real run; this is not a guarantee of accepted AI claims or medical semantic correctness.

## Final presentation simplification

Both terminal report-bearing statuses (completed and partial) use the user-facing label «Поиск завершён». The detailed research outcome, evidence coverage, empty results and errors remain separately visible. No persistence or OpenAPI changes. Source statuses retain their own labels. The detail page preserves paused/cancelled states; compact run summaries still use the existing lifecycle enum.
