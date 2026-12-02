from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from radar.core.security.usernames import (
    USERNAME_MAX_LENGTH,
    USERNAME_MIN_LENGTH,
    USERNAME_PATTERN,
)

Username = Annotated[
    str,
    Field(
        min_length=USERNAME_MIN_LENGTH,
        max_length=USERNAME_MAX_LENGTH,
        pattern=USERNAME_PATTERN,
    ),
]
Password = Annotated[SecretStr, Field(min_length=12, max_length=128)]


class SecretInput(BaseModel):
    # Never strip whitespace from a password. Do not show input in ValidationError.__str__.
    model_config = ConfigDict(
        extra="forbid", hide_input_in_errors=True, str_strip_whitespace=False
    )


class UserRegister(SecretInput):
    username: Username
    password: Password
    role: Literal["viewer", "researcher"]


class RefreshRequest(SecretInput):
    refresh_token: Annotated[SecretStr, Field(min_length=1, max_length=8192)]


class TokenPair(BaseModel):
    # Token endpoints intentionally return tokens. repr=False prevents accidental repr logging.
    access_token: str = Field(repr=False)
    refresh_token: str = Field(repr=False)
    token_type: Literal["bearer"] = "bearer"
