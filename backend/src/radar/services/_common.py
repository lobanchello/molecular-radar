"""Shared service mechanics; no business-independent base service."""

import json
from copy import deepcopy
from datetime import UTC, datetime
from functools import wraps
from hashlib import sha256
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError

from radar.core.exceptions.base import BusinessValidationError, ConflictError
from radar.core.exceptions.runs import RunNotCompletedError, RunNotFoundError
from radar.core.exceptions.sources import SourceRecordNotFoundError
from radar.repositories.runs import RunRepository
from radar.repositories.source_records import SourceRecordRepository
from radar.schemas.common import Page, Pagination


def operation(fn):
    """Own transaction if none exists; caller owns an explicitly existing transaction.
    Nested operations never commit independently. Do not catch failures in an outer transaction.
    """

    @wraps(fn)
    async def wrapped(self, *args, **kwargs):
        if self.session.in_transaction():
            return await fn(self, *args, **kwargs)
        try:
            async with self.session.begin():
                return await fn(self, *args, **kwargs)
        except IntegrityError as exc:
            code = getattr(exc.orig, "sqlstate", None)
            if code == "23505":
                raise ConflictError("A unique record already exists.") from exc
            if code in {"23503", "23502", "23514"}:
                raise BusinessValidationError(
                    "Data violates a storage constraint."
                ) from exc
            raise

    return wrapped


def utcnow():
    return datetime.now(UTC)


def require(value, error):
    if value is None:
        raise error()
    return value


def dump(model: BaseModel, *, json_mode=False, **kwargs):
    return model.model_dump(mode="json" if json_mode else "python", **kwargs)


def mixed_dump(model, json_fields=(), **kwargs):
    data = dump(model, **kwargs)
    j = dump(model, json_mode=True, **kwargs)
    for key in json_fields:
        if key in data:
            data[key] = j[key]
    return data


def digest(value):
    return sha256(
        json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def page(schema, rows, total, limit, offset):
    return Page[schema](
        items=[schema.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def paginate(schema, rows, limit=20, offset=0):
    Pagination(limit=limit, offset=offset)
    return page(schema, rows[offset : offset + limit], len(rows), limit, offset)


async def frozen_run(session, run_id):
    repo = RunRepository(session)
    run = require(await repo.get_by_id(run_id), RunNotFoundError)
    result = await repo.get_result(run_id)
    if not isinstance(result, dict) or run.snapshot_id is None:
        raise RunNotCompletedError()
    return run, deepcopy(result)


def items(result, key):
    data = result.get(key, [])
    if not isinstance(data, list):
        raise BusinessValidationError(f"Invalid frozen section: {key}")
    return data


def by_id(rows, entity_id, error):
    return require(
        next((x for x in rows if str(x.get("id")) == str(entity_id)), None), error
    )


def matches(row, **filters):
    return all(v is None or str(row.get(k)) == str(v) for k, v in filters.items())


def uuid_set(values):
    return {UUID(str(v)) for v in values if v is not None}


async def check_records(session, ids):
    ids = uuid_set(ids)
    if ids:
        rows = await SourceRecordRepository(session).get_by_ids(list(ids))
        if {r.id for r in rows} != ids:
            raise SourceRecordNotFoundError()
    return ids


def evidence_ids(obj):
    """Only explicit evidence keys, never arbitrary entity IDs."""
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in {"source_record_id", "record_id"} and v is not None:
                out.add(UUID(str(v)))
            elif k in {
                "source_record_ids",
                "record_ids",
                "evidence_refs",
            } and isinstance(v, list):
                out |= uuid_set(v)
            elif k == "evidence" and isinstance(v, list):
                out |= uuid_set(x["id"] for x in v if isinstance(x, dict) and "id" in x)
                out |= evidence_ids(v)
            else:
                out |= evidence_ids(v)
    elif isinstance(obj, list):
        for value in obj:
            out |= evidence_ids(value)
    return out


def normalize_text(value):
    return " ".join(value.split()).casefold()


def require_valid(condition, message):
    if not condition:
        raise BusinessValidationError(message)
