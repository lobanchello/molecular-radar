"""Login and rotation. Token-related failures never expose supplied credentials."""

import re
from datetime import UTC, datetime
from uuid import uuid4

from radar.core.exceptions.auth import AuthenticationError, UsernameConflictError
from radar.core.security.passwords import (
    hash_password,
    valid_password_length,
    verify_password,
)
from radar.core.security.principal import CurrentUser
from radar.core.security.tokens import TokenCodec
from radar.db.models import AuthSession
from radar.repositories.auth_sessions import AuthSessionRepository
from radar.repositories.users import UserRepository
from radar.schemas.auth import UserRegister
from radar.schemas.users import UserRead

from ._common import operation


class AuthService:
    def __init__(self, session, codec: TokenCodec):
        self.session = session
        self.codec = codec
        self.users = UserRepository(session)
        self.sessions = AuthSessionRepository(session)

    @operation
    async def register(self, payload: UserRegister) -> UserRead:
        # Revalidate even internal constructed payloads. Client cannot set activity or admin role.
        payload = UserRegister.model_validate(payload.model_dump())
        password_hash = await hash_password(payload.password.get_secret_value())
        user = await self.users.insert_user(
            username=payload.username, password_hash=password_hash, role=payload.role
        )
        if user is None:
            raise UsernameConflictError()
        return UserRead.model_validate(user)

    async def login(self, username: str, password: str):
        # Dedicated transaction; no token is returned before session creation commits.
        if self.session.in_transaction():
            raise RuntimeError("Login requires a fresh session.")
        if (
            not isinstance(username, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", username)
            or not valid_password_length(password)
        ):
            raise AuthenticationError()
        async with self.session.begin():
            user = await self.users.get_by_username(username)
            checked_hash = user.password_hash if user is not None else None
            user_id = user.id if user is not None else None
        if not await verify_password(password, checked_hash) or user_id is None:
            raise AuthenticationError()
        async with self.session.begin():
            # Consistent lock order: user, then session. Serialize against disabling.
            user = await self.users.get_for_update(user_id)
            if user is None or not user.is_active or user.password_hash != checked_hash:
                raise AuthenticationError()
            now = datetime.now(UTC)
            sid, jti = uuid4(), uuid4()
            expires = self.codec.session_expiry(now)
            await self.sessions.add(
                AuthSession(
                    id=sid,
                    user_id=user.id,
                    refresh_jti=jti,
                    created_at=now,
                    expires_at=expires,
                )
            )
            pair = self.codec.issue_pair(
                user_id=user.id,
                session_id=sid,
                refresh_jti=jti,
                session_expires_at=expires,
                now=now,
            )
        return pair

    async def authenticate(self, token: str) -> CurrentUser:
        claims = self.codec.decode(token, "access")
        async with self.session.begin():
            user = await self.sessions.get_active_user(
                user_id=claims.user_id,
                session_id=claims.session_id,
                now=datetime.now(UTC),
            )
            if user is None:
                raise AuthenticationError()
            return CurrentUser(user.id, user.username, user.role, claims.session_id)

    async def refresh(self, token: str):
        claims = self.codec.decode(token, "refresh")
        if self.session.in_transaction():
            raise RuntimeError("Refresh requires a fresh session.")
        replay = False
        pair = None
        async with self.session.begin():
            user = await self.users.get_for_update(claims.user_id)
            row = (
                await self.sessions.get_for_update(claims.session_id)
                if user is not None
                else None
            )
            now = datetime.now(UTC)
            if (
                user is None
                or not user.is_active
                or row is None
                or row.user_id != claims.user_id
                or row.revoked_at is not None
                or row.expires_at <= now
                or claims.expires_at <= int(now.timestamp())
            ):
                raise AuthenticationError()
            if row.refresh_jti != claims.jti:
                row.revoked_at = now
                replay = True
            else:
                row.refresh_jti = uuid4()
                pair = self.codec.issue_pair(
                    user_id=user.id,
                    session_id=row.id,
                    refresh_jti=row.refresh_jti,
                    session_expires_at=row.expires_at,
                    now=now,
                )
            await self.session.flush()
        # Important: do not throw inside the transaction that records the revocation.
        if replay or pair is None:
            raise AuthenticationError()
        return pair

    @operation
    async def logout(self, current_user: CurrentUser) -> None:
        await self.users.get_for_update(current_user.id)
        row = await self.sessions.get_for_update(current_user.session_id)
        if row is None or row.user_id != current_user.id:
            raise AuthenticationError()
        if row.revoked_at is None:
            row.revoked_at = datetime.now(UTC)
            await self.session.flush()
