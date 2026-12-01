"""Opt-in PostgreSQL tests against a separate database upgraded to revision 0003."""

import os
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, insert
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from radar.db.models import AuthSession, Disease, Run, RunPermission, User


@pytest.fixture
def connection():
    url = os.getenv("RADAR_CLINICAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip(
            "Set RADAR_CLINICAL_TEST_DATABASE_URL to a separate database migrated to 0003."
        )
    db_url = make_url(url)
    if db_url.get_backend_name() != "postgresql":
        pytest.fail("PostgreSQL is required for these tests.")
    if db_url.drivername == "postgresql":
        db_url = db_url.set(drivername="postgresql+psycopg")
    engine = create_engine(db_url, hide_parameters=True)
    try:
        with engine.connect() as conn:
            tx = conn.begin()
            try:
                yield conn
            finally:
                tx.rollback()
    finally:
        engine.dispose()


def test_case_insensitive_user_unique_and_role_check(connection):
    login = "Fixture_" + uuid4().hex
    # Synthetic hash-shaped fixture only; real hash validation is a service-layer task.
    values = {"username": login, "password_hash": "$argon2id$fixture", "role": "viewer"}
    connection.execute(insert(User).values(**values))
    with pytest.raises(IntegrityError), connection.begin_nested():
        connection.execute(insert(User).values(**{**values, "username": login.upper()}))
    with pytest.raises(IntegrityError), connection.begin_nested():
        connection.execute(
            insert(User).values(
                **{**values, "username": login + "x", "role": "superuser"}
            )
        )


def test_owner_session_and_permission_constraints(connection):
    def user(role):
        return connection.execute(
            insert(User)
            .values(
                username="fixture_" + uuid4().hex,
                password_hash="$argon2id$fixture",
                role=role,
            )
            .returning(User.id)
        ).scalar_one()

    owner, recipient = user("researcher"), user("viewer")
    name = "Fixture " + uuid4().hex
    disease = connection.execute(
        insert(Disease).values(name=name, name_en=name).returning(Disease.id)
    ).scalar_one()
    today = date.today()
    values = {
        "disease_id": disease,
        "period_start": today,
        "period_end": today,
        "as_of": today,
    }
    with pytest.raises(IntegrityError), connection.begin_nested():
        connection.execute(insert(Run).values(**values))
    run = connection.execute(
        insert(Run).values(**values, owner_id=owner).returning(Run.id)
    ).scalar_one()
    grant = {"run_id": run, "user_id": recipient}
    connection.execute(insert(RunPermission).values(**grant))
    with pytest.raises(IntegrityError), connection.begin_nested():
        connection.execute(insert(RunPermission).values(**grant))
    now = datetime.now(UTC)
    session_values = {"user_id": owner, "refresh_jti": uuid4(), "created_at": now}
    connection.execute(
        insert(AuthSession).values(**session_values, expires_at=now + timedelta(days=7))
    )
    with pytest.raises(IntegrityError), connection.begin_nested():
        connection.execute(
            insert(AuthSession).values(
                **session_values, expires_at=now + timedelta(days=7)
            )
        )
    with pytest.raises(IntegrityError), connection.begin_nested():
        connection.execute(
            insert(AuthSession).values(
                **{**session_values, "refresh_jti": uuid4()}, expires_at=now
            )
        )
