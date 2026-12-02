from typing import Literal
from uuid import UUID

from .common import Schema


class ExportRequest(Schema):
    resource_type: Literal["run", "dossier", "market_scenario"]
    resource_id: UUID
    format: Literal["json", "xlsx"]


class ComparisonExportRequest(Schema):
    from_run_id: UUID
    to_run_id: UUID
    format: Literal["json", "xlsx"]
