from .base import ConflictError, InvalidStateError, NotFoundError


class SnapshotNotFoundError(NotFoundError):
    default_code = "SNAPSHOT_NOT_FOUND"
    default_message = "Snapshot not found."


class SnapshotFrozenError(InvalidStateError):
    default_code = "SNAPSHOT_FROZEN"
    default_message = "The snapshot is frozen."


class SnapshotMismatchError(ConflictError):
    default_code = "SNAPSHOT_MISMATCH"
    default_message = "The snapshot does not match the requested run."
