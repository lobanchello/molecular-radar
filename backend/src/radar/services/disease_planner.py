"""Prepare draft profiles without persisting or starting monitoring."""

import re

import httpx
from pydantic import ValidationError

from radar.clients.ai import AIClient
from radar.core.config import settings
from radar.core.exceptions.tasks import PermanentError, TemporaryError
from radar.schemas.diseases import DiseaseCreate, DiseasePreparation

from ._common import normalize_text
from .access import require_researcher
from .sources import SourceService

_MESH_LOOKUP = "https://id.nlm.nih.gov/mesh/lookup/descriptor"


async def find_mesh_reference(name: str) -> str | None:
    """Accept only an exact term and a document identifier returned by NLM."""
    try:
        async with httpx.AsyncClient(timeout=4.0, trust_env=False) as client:
            response = await client.get(
                _MESH_LOOKUP, params={"label": name, "match": "exact", "limit": 3}
            )
            response.raise_for_status()
            rows = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(rows, list):
        return None
    for item in rows:
        if not isinstance(item, dict) or not isinstance(item.get("label"), str):
            continue
        if normalize_text(item["label"]) != normalize_text(name):
            continue
        uri = item.get("resource")
        if isinstance(uri, str) and re.fullmatch(
            r"https?://id\.nlm\.nih\.gov/mesh/D[0-9]{6,9}", uri
        ):
            return uri.replace("http://", "https://", 1)
    return None


class DiseasePlanner:
    def __init__(self, session, catalog):
        self.session = session
        self.catalog = catalog

    async def prepare(self, payload, user):
        require_researcher(user)
        catalog = await self.catalog.list(q=payload.query, limit=25, current_user=user)
        query = normalize_text(payload.query)
        exact = [
            entry
            for entry in catalog.items
            if query
            in {
                normalize_text(name)
                for name in (
                    entry.name,
                    entry.name_en,
                    *(alias.name for alias in entry.aliases),
                )
            }
        ]
        if exact:
            return DiseasePreparation(
                status="existing" if len(exact) == 1 else "needs_clarification",
                matches=exact,
                ambiguities=["Выберите подходящий профиль или уточните подтип."]
                if len(exact) > 1
                else [],
            )
        token = settings.ai_service_token
        if token is None or not token.get_secret_value():
            return DiseasePreparation(status="unavailable", matches=catalog.items)
        try:
            async with AIClient(
                settings.ai_service_url, token.get_secret_value(), timeout=30
            ) as client:
                reply = await client.request(
                    "diseases/prepare", payload.model_dump(mode="json")
                )
            data = reply["result"]
            if not isinstance(data, dict):
                raise TypeError("Invalid disease preparation result.")
            ambiguities = data.get("ambiguities", [])
            alternatives = data.get("alternatives", [])
            profile = data.get("profile")
            if profile is None:
                return DiseasePreparation(
                    status="needs_clarification",
                    matches=catalog.items,
                    alternatives=alternatives,
                    ambiguities=ambiguities,
                )

            draft = DiseaseCreate.model_validate(profile)
            canonical_matches = await self.catalog.list(
                q=draft.name_en, limit=25, current_user=user
            )
            matching_profiles = [
                entry
                for entry in canonical_matches.items
                if normalize_text(entry.name_en) == normalize_text(draft.name_en)
                and normalize_text(entry.subtype or "")
                == normalize_text(draft.subtype or "")
            ]
            if matching_profiles:
                return DiseasePreparation(status="existing", matches=matching_profiles)
            reference = await find_mesh_reference(draft.name_en)
            query_term = (
                '"' + draft.name_en.replace("\\", "\\\\").replace('"', '\\"') + '"'
            )
            sources = await SourceService(self.session).get_enabled_sources()
            official = [
                source
                for source in sources
                if source.kind in {"registry", "publication", "regulator"}
            ]
            available = {source.adapter_key for source in official}
            search_queries = {
                key: [query_term + suffix]
                for key, suffix in (
                    ("clinicaltrials", ""),
                    ("pubmed", "[Title/Abstract]"),
                )
                if key in available
                or any(
                    key in source.base_url.casefold().replace(".", "")
                    for source in official
                )
            }
            return DiseasePreparation(
                status="draft",
                matches=catalog.items,
                profile=draft.model_copy(update={"search_queries": search_queries}),
                ambiguities=ambiguities,
                alternatives=alternatives,
                terminology_source=reference,
                sources=official,
            )
        except (
            TemporaryError,
            PermanentError,
            KeyError,
            TypeError,
            ValueError,
            ValidationError,
        ):
            return DiseasePreparation(status="unavailable", matches=catalog.items)
