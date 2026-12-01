from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from radar_ai.core.errors import AIError
from radar_ai.schemas.contracts import ToolCall


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Search(Args):
    query: Annotated[str, Field(min_length=1, max_length=300)]
    limit: int = Field(default=3, ge=1, le=5)


class Identifier(Args):
    external_id: Annotated[str, Field(min_length=1, max_length=100)]


class Lookup(Args):
    name: Annotated[str, Field(min_length=1, max_length=200)]


class Conversion(Args):
    biomarker: Annotated[str, Field(min_length=1, max_length=80)]
    value: Annotated[str, Field(pattern=r"^-?\d{1,15}(\.\d{1,12})?$")]
    from_unit: Annotated[str, Field(min_length=1, max_length=40)]
    to_unit: Annotated[str, Field(min_length=1, max_length=40)]


class Empty(Args):
    pass


TOOL_SPECS = {
    "search_clinical_trials": Search,
    "get_clinical_trial": Identifier,
    "search_publications": Search,
    "get_publication": Identifier,
    "search_regulatory_actions": Search,
    "get_molecule_identifiers": Lookup,
    "get_evidence": Identifier,
    "search_collected_records": Search,
    "lookup_disease_dictionary": Empty,
    "lookup_molecule_aliases": Lookup,
    "convert_biomarker_units": Conversion,
}
EXTERNAL = set(TOOL_SPECS) - {
    "get_evidence",
    "search_collected_records",
    "lookup_disease_dictionary",
    "lookup_molecule_aliases",
    "convert_biomarker_units",
}


def validate_call(call, context):
    if call.name not in context.allowed_tools or (
        context.replay and call.name in EXTERNAL
    ):
        raise AIError("TOOL_NOT_ALLOWED", 422)
    try:
        args = TOOL_SPECS[call.name].model_validate(call.arguments).model_dump()
    except (ValueError, KeyError) as exc:
        raise AIError("INVALID_TOOL_ARGUMENTS", 422) from exc
    return ToolCall(id=call.id, name=call.name, arguments=args)


def external_toolset(context):
    # Explicit tools produced via schema-specific functions, not arbitrary URLs or code.
    from pydantic_ai.tools import ToolDefinition
    from pydantic_ai.toolsets import ExternalToolset

    names = [n for n in context.allowed_tools if not (context.replay and n in EXTERNAL)]
    return ExternalToolset(
        [
            ToolDefinition(
                name=n,
                description=n.replace("_", " "),
                parameters_json_schema=TOOL_SPECS[n].model_json_schema(),
            )
            for n in dict.fromkeys(names)
        ]
    )
