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
