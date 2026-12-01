"""Reusable SQL scopes. Always apply before limit/offset and COUNT."""

from sqlalchemy import or_, select

from radar.db.models import Dossier, Run, RunPermission, SnapshotRecord


def readable_run(user_id):
    return or_(
        Run.owner_id == user_id,
        select(RunPermission.run_id)
        .where(RunPermission.run_id == Run.id, RunPermission.user_id == user_id)
        .correlate(Run)
        .exists(),
    )


def readable_run_ids(user_id):
    return select(Run.id).where(readable_run(user_id))


def readable_dossier_ids(user_id):
    return select(Dossier.id).where(Dossier.run_id.in_(readable_run_ids(user_id)))


def readable_snapshot_ids(user_id, *, disease_id=None, owned=False):
    stmt = select(Run.snapshot_id).where(
        Run.snapshot_id.is_not(None),
        Run.owner_id == user_id if owned else readable_run(user_id),
    )
    if disease_id is not None:
        stmt = stmt.where(Run.disease_id == disease_id)
    return stmt


def readable_record_ids(user_id):
    return select(SnapshotRecord.source_record_id).where(
        SnapshotRecord.snapshot_id.in_(readable_snapshot_ids(user_id))
    )
