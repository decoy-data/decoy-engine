"""The `read_as_text` key that every source type shares, and how it stays out of a dump.

An empty list means the same as no key. Neither is written to a dump, so a config that never
used the key keeps its dump and its physical plan hash.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import (
    BaseModel,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from decoy_engine.contracts.read_as_text import READ_AS_TEXT_KEY
from decoy_engine.errors import ConfigRuleError


def strip_serialization(node: Any) -> Any:
    """Return `node` (a pydantic core-schema tree) with every `serialization`
    entry removed, so a JSON-schema handler regenerates the field schema instead
    of the generic object a custom serializer otherwise produces."""
    if isinstance(node, dict):
        return {k: strip_serialization(v) for k, v in node.items() if k != "serialization"}
    if isinstance(node, list):
        return [strip_serialization(item) for item in node]
    return node


def without_empty_declaration(dump: dict[str, Any]) -> dict[str, Any]:
    if not dump.get(READ_AS_TEXT_KEY):
        dump.pop(READ_AS_TEXT_KEY, None)
    return dump


class ReadAsTextSource(BaseModel):
    """The base of each source type: the shared key, its format rule and its place in a dump."""

    read_as_text: list[Annotated[str, Field(min_length=1)]] | None = Field(
        default=None,
        description=(
            "parquet only. Columns stored as whole numbers (an integer, or a decimal with "
            "scale 0) to read as the text of their digits, so that they mask and join like the "
            "same column of a CSV file."
        ),
    )

    @model_validator(mode="after")
    def _read_as_text_is_for_parquet(self) -> ReadAsTextSource:
        if self.read_as_text and getattr(self, "format", None) != "parquet":
            raise ConfigRuleError("read_as_text is only valid when format='parquet'")
        return self

    @model_serializer(mode="wrap")
    def _omit_empty_declaration(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return without_empty_declaration(handler(self))

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> Any:
        # A wrap serializer makes pydantic report the SERIALIZATION schema as a generic object.
        # The model node sits under `model_validator(mode="after")` wrappers, so the entry to drop
        # is nested, not top-level. Strip every `serialization` entry in the core-schema tree,
        # then re-ask, so the serialization JSON schema still enumerates the fields.
        schema = handler(core_schema)
        if "properties" not in schema and "$ref" not in schema:
            schema = handler(strip_serialization(core_schema))
        return schema
