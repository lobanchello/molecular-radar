"""Control-flow checks for transactional session rotation; real row locks in test_auth_postgresql."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import SecretStr

from radar.core.exceptions.auth import AuthenticationError
from radar.core.security.tokens import TokenCodec
from radar.services.auth import AuthService


class Transaction:
    """Simulate rollback of a single ORM row on an exception inside begin()."""

    def __init__(self, row):
        self.row = row
        self.active = False
        self.commits = 0
        self.rollbacks = 0

    def in_transaction(self):
        return self.active

    @asynccontextmanager
    async def begin(self):
        assert not self.active
        self.active = True
        before = vars(self.row).copy()
        try:
            yield
        except BaseException:
            vars(self.row).update(before)
            self.rollbacks += 1
            raise
        else:
            self.commits += 1
        finally:
            self.active = False

    async def flush(self):
        assert self.active


def fixture():
    codec = TokenCodec(
        SimpleNamespace(
            jwt_secret_key=SecretStr("test-only-" + "q" * 48),
            jwt_audience="unit-radar",
            access_token_expire_minutes=60,
            refresh_token_expire_days=7,
        )
    )
    now = datetime.now(UTC)
    user = SimpleNamespace(
        id=uuid4(), username="unit-researcher", role="researcher", is_active=True
    )
    row = SimpleNamespace(
        id=uuid4(),
        user_id=user.id,
        refresh_jti=uuid4(),
        revoked_at=None,
        expires_at=codec.session_expiry(now),
    )
    db = Transaction(row)
    svc = AuthService(db, codec)
    svc.users = SimpleNamespace(get_for_update=AsyncMock(return_value=user))

    async def lookup(**kwargs):
        return (
            user
            if (
                user.is_active
                and row.revoked_at is None
                and kwargs["user_id"] == user.id
                and kwargs["session_id"] == row.id
                and kwargs["now"] < row.expires_at
            )
            else None
        )

    svc.sessions = SimpleNamespace(
        get_for_update=AsyncMock(return_value=row), get_active_user=lookup
    )
    pair = codec.issue_pair(
        user_id=user.id,
        session_id=row.id,
        refresh_jti=row.refresh_jti,
        session_expires_at=row.expires_at,
        now=now,
    )
    return svc, db, row, user, pair


def test_replay_revocation_commits_before_error():
    async def work():
        svc, db, row, user, old = fixture()
        old_jti = row.refresh_jti
        new = await svc.refresh(old.refresh_token)
        assert row.refresh_jti != old_jti and db.commits == 1
        assert (await svc.authenticate(new.access_token)).id == user.id
        with pytest.raises(AuthenticationError):
            await svc.refresh(old.refresh_token)
        assert row.revoked_at is not None and db.rollbacks == 0
        for token in (new.access_token, old.access_token):
            with pytest.raises(AuthenticationError):
                await svc.authenticate(token)
        with pytest.raises(AuthenticationError):
            await svc.refresh(new.refresh_token)

    asyncio.run(work())


def test_logout_revokes_session_and_token_types_are_not_interchangeable():
    async def work():
        svc, db, row, user, pair = fixture()
        with pytest.raises(AuthenticationError):
            await svc.authenticate(pair.refresh_token)
        with pytest.raises(AuthenticationError):
            await svc.refresh(pair.access_token)
        principal = await svc.authenticate(pair.access_token)
        await svc.logout(principal)
        assert row.revoked_at is not None
        with pytest.raises(AuthenticationError):
            await svc.authenticate(pair.access_token)
        with pytest.raises(AuthenticationError):
            await svc.refresh(pair.refresh_token)

    asyncio.run(work())
