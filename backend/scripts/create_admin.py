"""Create the initial admin without placing passwords in process arguments."""

import argparse
import asyncio
import getpass
import os
import sys
import warnings

from pydantic import TypeAdapter, ValidationError

from radar.core.security.passwords import hash_password, valid_password_length
from radar.db.session import async_session_maker, engine
from radar.repositories.users import UserRepository
from radar.schemas.auth import Username


async def create_admin(username: str) -> int:
    try:
        async with async_session_maker() as session:
            repo = UserRepository(session)
            async with session.begin():
                existing = await repo.get_by_username(username)
                if existing is not None:
                    print(
                        "Administrator already exists."
                        if existing.role == "admin"
                        else "Username is occupied by a non-admin account."
                    )
                    return 0 if existing.role == "admin" else 1
            password = os.environ.get("ADMIN_PASSWORD")
            if password is None:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", getpass.GetPassWarning)
                    password = getpass.getpass("Administrator password: ")
                    confirmation = getpass.getpass("Confirm password: ")
                if password != confirmation:
                    print("Passwords do not match.", file=sys.stderr)
                    return 1
            if not valid_password_length(password):
                print("Password must contain 12–128 characters.", file=sys.stderr)
                return 1
            encoded = await hash_password(password)
            del password
            async with session.begin():
                row = await repo.insert_user(
                    username=username, password_hash=encoded, role="admin"
                )
                if row is None:
                    existing = await repo.get_by_username(username)
                    if existing is not None and existing.role == "admin":
                        print("Administrator already exists.")
                        return 0
                    print("Username is occupied.", file=sys.stderr)
                    return 1
            print("Administrator created.")
            return 0
    except Exception:
        # Never print DB parameters, hash, credentials, exception detail or traceback.
        print(
            "Administrator creation failed. Check database connectivity and migrations.",
            file=sys.stderr,
        )
        return 1
    finally:
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", required=True)
    args = parser.parse_args()
    try:
        username = TypeAdapter(Username).validate_python(args.username)
    except ValidationError:
        parser.error(
            "Invalid username (3–64 ASCII letters, digits, dot, underscore or hyphen)."
        )
    raise SystemExit(
        asyncio.run(
            create_admin(username),
            loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
        )
    )


if __name__ == "__main__":
    main()
