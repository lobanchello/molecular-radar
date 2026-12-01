"""Passwords never enter SQL, logs or public DTOs as plaintext."""

# Explicit, reproducible Argon2id parameters. Bound concurrent CPU/memory work.
from anyio import CapacityLimiter, to_thread
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)
# Fixed dummy hash for unknown usernames: valid Argon2id encoding, no user secret.
_DUMMY = _hasher.hash("not-a-user-password")
_limiter = CapacityLimiter(4)


def valid_password_length(password: str) -> bool:
    return 12 <= len(password) <= 128


async def hash_password(password: str) -> str:
    if not valid_password_length(password):
        raise ValueError("Password length is invalid.")
    return await to_thread.run_sync(_hasher.hash, password, limiter=_limiter)


async def verify_password(password: str, password_hash: str | None) -> bool:
    if not valid_password_length(password):
        return False

    def verify() -> bool:
        try:
            ok = _hasher.verify(password_hash or _DUMMY, password)
            return bool(ok and password_hash is not None)
        except (VerificationError, InvalidHashError):
            return False

    return await to_thread.run_sync(verify, limiter=_limiter)
