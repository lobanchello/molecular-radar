import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from pydantic import SecretStr, ValidationError

from radar.core.exceptions.auth import AuthenticationError
from radar.core.security.passwords import hash_password, verify_password
from radar.core.security.tokens import TokenCodec
from radar.schemas.auth import UserRegister

SECRET = "unit-test-only-" + "x" * 48


def codec():
    return TokenCodec(
        SimpleNamespace(
            jwt_secret_key=SecretStr(SECRET),
            jwt_audience="molecular-radar",
            access_token_expire_minutes=60,
            refresh_token_expire_days=7,
        )
    )


def make_pair():
    c = codec()
    now = datetime.now(UTC)
    pair = c.issue_pair(
        user_id=uuid4(),
        session_id=uuid4(),
        refresh_jti=uuid4(),
        session_expires_at=c.session_expiry(now),
        now=now,
    )
    return c, pair


def test_registration_schema_and_password_whitespace():
    password = "  long test pass  "
    for role in ("viewer", "researcher"):
        payload = UserRegister(username="User.A", password=password, role=role)
        assert payload.password.get_secret_value() == password
        assert password not in repr(payload)
    for kwargs in (
        {"role": "admin"},
        {"role": "viewer", "is_active": False},
        {"role": "viewer", "password": "short"},
        {"role": "viewer", "password": "p" * 129},
    ):
        data = {"username": "User.A", "password": password}
        data.update(kwargs)
        with pytest.raises(ValidationError) as exc:
            UserRegister.model_validate(data)
        assert password not in str(exc.value)
    with pytest.raises(ValidationError):
        UserRegister(username="User.A", password=password)


def test_argon2id_password():
    async def work():
        raw = " a valid pass  "
        a = await hash_password(raw)
        b = await hash_password(raw)
        assert a.startswith("$argon2id$") and a != b and raw not in a
        assert await verify_password(raw, a)
        assert not await verify_password(raw.strip(), a)
        assert not await verify_password(raw, None)

    asyncio.run(work())


def test_token_claims_type_and_session():
    c, p = make_pair()
    a = c.decode(p.access_token, "access")
    r = c.decode(p.refresh_token, "refresh")
    assert a.user_id == r.user_id and a.session_id == r.session_id and a.jti != r.jti
    assert a.expires_at - a.issued_at == 3600
    assert r.expires_at - r.issued_at == 604800
    for token, wrong_type in ((p.access_token, "refresh"), (p.refresh_token, "access")):
        with pytest.raises(AuthenticationError):
            c.decode(token, wrong_type)
    assert p.access_token not in repr(p)


@pytest.mark.parametrize(
    "change",
    [
        {"aud": "other"},
        {"exp": 0},
        {"iat": 4102444800},
        {"sub": "not-uuid"},
        {"sid": "not-uuid"},
        {"jti": "not-uuid"},
        {"type": "refresh"},
        {"exp": "9999999999"},
    ],
)
def test_invalid_claims(change):
    c, p = make_pair()
    data = jwt.decode(
        p.access_token, SECRET, algorithms=["HS256"], audience="molecular-radar"
    )
    data.update(change)
    with pytest.raises(AuthenticationError):
        c.decode(jwt.encode(data, SECRET, algorithm="HS256"), "access")


def test_missing_claim_and_wrong_signature_and_algorithm():
    c, p = make_pair()
    data = jwt.decode(
        p.access_token, SECRET, algorithms=["HS256"], audience="molecular-radar"
    )
    no_sid = dict(data)
    del no_sid["sid"]
    for token in (
        jwt.encode(no_sid, SECRET, algorithm="HS256"),
        jwt.encode(data, "wrong-secret-" + "z" * 48, algorithm="HS256"),
        jwt.encode(data, SECRET, algorithm="HS384"),
        jwt.encode(data, key="", algorithm="none"),
    ):
        with pytest.raises(AuthenticationError):
            c.decode(token, "access")


def test_user_read_never_serializes_password_or_hash():
    from radar.schemas.users import UserRead

    row = SimpleNamespace(
        id=uuid4(),
        username="user-x",
        role="viewer",
        is_active=True,
        created_at=datetime.now(UTC),
        password="never-returned",
        password_hash="$argon2id$secret-hash",
    )
    payload = UserRead.model_validate(row).model_dump(mode="json")
    assert set(payload) == {"id", "username", "role", "is_active", "created_at"}
    assert "never-returned" not in str(payload) and "secret-hash" not in str(payload)


def test_sqlalchemy_parameter_logging_is_hidden(caplog):
    # Verify the same engine setting used by db/session.py without a live PostgreSQL server.
    from sqlalchemy import create_engine, text

    engine = create_engine(
        "sqlite+pysqlite:///:memory:", echo=True, hide_parameters=True
    )
    secret = "do-not-log-this-parameter-" + uuid4().hex
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(text("select :value"), {"value": secret}).scalar_one()
                == secret
            )
        assert secret not in caplog.text
        assert "parameters hidden" in caplog.text.lower()
    finally:
        engine.dispose()
