from dataclasses import dataclass
from typing import Literal
from uuid import UUID

Role = Literal["viewer", "researcher", "admin"]


@dataclass(frozen=True, slots=True)
class CurrentUser:
    id: UUID
    username: str
    role: Role
    session_id: UUID
