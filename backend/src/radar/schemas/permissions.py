from datetime import datetime
from uuid import UUID

from .auth import Username
from .common import ReadSchema, Schema


class PermissionCreate(Schema):
    username: Username


class PermissionRead(ReadSchema):
    run_id: UUID
    user_id: UUID
    username: str
    granted_at: datetime
