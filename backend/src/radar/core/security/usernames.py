import re

USERNAME_MIN_LENGTH = 3
USERNAME_MAX_LENGTH = 64
USERNAME_PATTERN = r"^[A-Za-z0-9_.-]+$"
USERNAME_FULL_PATTERN = r"[A-Za-z0-9_.-]{3,64}"


def valid_username(username: str) -> bool:
    return (
        isinstance(username, str)
        and re.fullmatch(USERNAME_FULL_PATTERN, username) is not None
    )
