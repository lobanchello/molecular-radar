from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

import jwt

from radar.core.config import Settings
from radar.core.exceptions.auth import AuthenticationError
from radar.schemas.auth import TokenPair

TokenType = Literal["access", "refresh"]


@dataclass(frozen=True, slots=True)
class TokenClaims:
    user_id: UUID
    session_id: UUID
    jti: UUID
    issued_at: int
    expires_at: int
    token_type: TokenType


class TokenCodec:
    def __init__(self, config: Settings):
        self._secret = config.jwt_secret_key.get_secret_value()
        self._audience = config.jwt_audience
        self._access_lifetime = timedelta(minutes=config.access_token_expire_minutes)
        self._session_lifetime = timedelta(days=config.refresh_token_expire_days)

    def session_expiry(self, now: datetime) -> datetime:
        # Whole-second precision shared with JWT NumericDate.
        return (now + self._session_lifetime).replace(microsecond=0)

    def _encode(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        jti: UUID,
        token_type: TokenType,
        now: datetime,
        expires_at: datetime,
    ) -> str:
        return jwt.encode(
            {
                "sub": str(user_id),
                "sid": str(session_id),
                "jti": str(jti),
                "type": token_type,
                "iat": int(now.timestamp()),
                "exp": int(expires_at.timestamp()),
                "aud": self._audience,
            },
            self._secret,
            algorithm="HS256",
        )

    def issue_pair(
        self,
        *,
        user_id: UUID,
        session_id: UUID,
        refresh_jti: UUID,
        session_expires_at: datetime,
        now: datetime | None = None,
    ) -> TokenPair:
        now = now or datetime.now(UTC)
        access_expiry = min(now + self._access_lifetime, session_expires_at)
        if int(access_expiry.timestamp()) <= int(now.timestamp()):
            raise AuthenticationError()
        return TokenPair(
            access_token=self._encode(
                user_id=user_id,
                session_id=session_id,
                jti=uuid4(),
                token_type="access",
                now=now,
                expires_at=access_expiry,
            ),
            refresh_token=self._encode(
                user_id=user_id,
                session_id=session_id,
                jti=refresh_jti,
                token_type="refresh",
                now=now,
                expires_at=session_expires_at,
            ),
        )

    def decode(self, token: str, expected: TokenType) -> TokenClaims:
        if not isinstance(token, str) or not 1 <= len(token) <= 8192:
            raise AuthenticationError()
        try:
            data = jwt.decode(
                token,
                self._secret,
                algorithms=["HS256"],
                audience=self._audience,
                options={
                    "require": ["sub", "sid", "jti", "type", "iat", "exp", "aud"],
                    "strict_aud": True,
                },
            )
            if (
                data["type"] != expected
                or type(data["iat"]) is not int
                or type(data["exp"]) is not int
            ):
                raise ValueError("Invalid token claims.")
            if data["exp"] <= data["iat"]:
                raise ValueError("Invalid token lifetime.")
            if not all(isinstance(data[k], str) for k in ("sub", "sid", "jti")):
                raise ValueError("Invalid token identifiers.")
            return TokenClaims(
                UUID(data["sub"]),
                UUID(data["sid"]),
                UUID(data["jti"]),
                data["iat"],
                data["exp"],
                expected,
            )
        except (jwt.PyJWTError, ValueError, TypeError, KeyError, OverflowError):
            raise AuthenticationError() from None
