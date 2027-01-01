"""The F06 declared parsing, casting and quarantine contract (version 1).

One discriminated, closed contract per mask column: ``logical_type``, ``parse_format``,
``sentinel_to_null``, ``error_policy`` and ``output_format``. Every format is identified by an
exact ``/v1`` id; an unknown id is a registered rejection, never a default. This module is a
leaf: it validates shape and cross-field cohesion and names the reason code of every rejection,
but it executes nothing (parsing and formatting live in ``decoy_engine.declared_casting``).

Pattern sources: PyArrow ``csv.ConvertOptions`` (explicit column types and null-token lists),
Python ``decimal`` (exact base-10 values; precision is bounded to Arrow's ``decimal128`` range
of 1..38 so a declared precision can never become a compute cost), Unicode TR35 (separators,
tokens and symbols vary by locale, so V1 requires every one of them to be declared and ships no
locale profile), and the IBM overpunch / zoned / packed-decimal conventions for the COBOL kinds.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic_core import PydanticCustomError

from decoy_engine.contracts._declared_base import (  # noqa: F401 -- re-exported contract surface
    _P,
    CATALOG_VERSION,
    INTEGER_WIDTHS,
    MAX_PRECISION,
    MAX_SENTINEL_BYTES,
    MAX_SENTINELS,
    MAX_TOKEN_BYTES,
    Align,
    ContractModel,
    DeclaredCastContractError,
    Direction,
    ErrorPolicy,
    LogicalType,
    WidthUnit,
    violation,
)
from decoy_engine.contracts._declared_formats import *  # noqa: F403 -- the format catalog
from decoy_engine.contracts._declared_formats import (  # noqa: F401
    _ADAPTERS,
    OUTPUT_MODELS,
    PARSE_MODELS,
    date_pattern,
    date_width,
    first_code,
    validate_format_spec,
)

# -- sentinel ----------------------------------------------------------------------------------


class ExactSentinelSetV1(ContractModel):
    """Ordered-unique exact tokens matched before parsing. Binary kinds list hex-encoded bytes."""

    id: Literal["sentinel/exact/v1"]
    values: list[str]

    @field_validator("values", mode="before")
    @classmethod
    def _values(cls, v: Any) -> list[str]:
        bad = (
            not isinstance(v, (list, tuple))
            or not 1 <= len(v) <= MAX_SENTINELS
            or any(not isinstance(x, str) for x in v)
            or len(set(v)) != len(v)
        )
        if bad:
            raise violation(
                _P.DECLARED_CAST_SENTINEL_CONFIG_INVALID,
                f"sentinel values must be 1..{MAX_SENTINELS} unique strings.",
            )
        return list(v)

    def decoded(self, *, binary: bool) -> tuple[Any, ...]:
        """Tokens as text, or as bytes for a binary kind; raises when a token is the wrong kind."""
        out: list[Any] = []
        for token in self.values:
            if binary:
                if len(token) % 2 or not re.fullmatch(r"[0-9a-fA-F]*", token):
                    raise violation(
                        _P.DECLARED_CAST_SENTINEL_CONFIG_INVALID,
                        "binary sentinels are hex strings.",
                    )
                raw: Any = bytes.fromhex(token)
            else:
                raw = token
            size = len(raw) if binary else len(token.encode("utf-8", "surrogatepass"))
            if size > MAX_SENTINEL_BYTES:
                raise violation(
                    _P.DECLARED_CAST_SENTINEL_CONFIG_INVALID,
                    f"a sentinel exceeds {MAX_SENTINEL_BYTES} encoded bytes.",
                )
            out.append(raw)
        if binary and len({t.lower() for t in self.values}) != len(self.values):
            raise violation(
                _P.DECLARED_CAST_SENTINEL_CONFIG_INVALID, "sentinel values must be unique."
            )
        return tuple(out)


def validate_sentinel_spec(spec: Any, *, binary: bool) -> ExactSentinelSetV1:
    try:
        model = ExactSentinelSetV1.model_validate(spec)
        model.decoded(binary=binary)
    except ValidationError as exc:
        code, message = first_code(exc)
        raise DeclaredCastContractError(code, message) from None
    except PydanticCustomError as exc:
        raise DeclaredCastContractError(exc.type, exc.message_template) from None
    return model


# -- the per-column contract -------------------------------------------------------------------

# One currency format that validates: the catalog's golden vector and the refusal example.
CURRENCY_EXAMPLE: dict[str, Any] = {
    "id": "currency/explicit/v1",
    "currency_code": "USD",
    "token": "$",
    "token_position": "prefix",
    "sign_style": "leading_minus",
    "precision": 8,
    "scale": 2,
    "radix": ".",
    "group": ",",
}


# One parse format per logical type that validates as written.
PARSE_EXAMPLES: dict[str, dict[str, Any]] = {
    "string": {"id": "string/exact/v1"},
    "integer": {"id": "integer/ascii/v1"},
    "decimal": {"id": "decimal/plain/v1", "precision": 12, "scale": 2},
    "date": {"id": "date/iso8601/v1"},
    "currency": CURRENCY_EXAMPLE,
}


def format_ids(direction: str) -> tuple[str, ...]:
    """Every format id that `parse_format` ("parse") or `output_format` ("output") takes."""
    table = _LOGICAL_FOR if direction == "parse" else _OUTPUT_LOGICAL
    return tuple(sorted(set().union(*table.values())))


_LOGICAL_FOR = {
    "string": {"string/exact/v1"},
    "integer": {"integer/ascii/v1"},
    "decimal": {
        "decimal/plain/v1",
        "decimal/grouped/v1",
        "cobol/overpunch-ascii-trailing/v1",
        "cobol/zoned-ebcdic-trailing/v1",
        "cobol/comp-3/v1",
    },
    "date": {"date/iso8601/v1", "date/strptime/v1"},
    "currency": {"currency/explicit/v1"},
}
_OUTPUT_LOGICAL = {
    "string": {"string/exact/v1"},
    "integer": {"integer/ascii/v1", "integer/zero-pad/v1"},
    "decimal": _LOGICAL_FOR["decimal"],
    "date": {"date/iso8601/v1", "date/strftime/v1"},
    "currency": {"currency/explicit/v1"},
}


class DeclaredColumnContractV1(BaseModel):
    """The whole per-column contract; construction proves the fields agree with each other."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    logical_type: LogicalType
    parse_format: Any
    sentinel_to_null: ExactSentinelSetV1 | None = None
    error_policy: ErrorPolicy = "fail"
    output_format: Any = None

    @field_validator("parse_format", mode="before")
    @classmethod
    def _parse(cls, v: Any) -> Any:
        return _ADAPTERS["parse"].validate_python(v)

    @field_validator("output_format", mode="before")
    @classmethod
    def _output(cls, v: Any) -> Any:
        return None if v is None else _ADAPTERS["output"].validate_python(v)

    @model_validator(mode="after")
    def _cohesive(self) -> DeclaredColumnContractV1:
        if self.parse_format.id not in _LOGICAL_FOR[self.logical_type]:
            raise violation(
                _P.DECLARED_CAST_CONTRACT_INVALID,
                "parse_format does not produce the declared logical_type.",
            )
        if self.output_format is not None:
            if self.output_format.id not in _OUTPUT_LOGICAL[self.logical_type]:
                raise violation(
                    _P.DECLARED_CAST_CONTRACT_INVALID,
                    "output_format does not render the declared logical_type.",
                )
            if (
                self.output_format.logical != self.parse_format.logical
                and self.logical_type != "currency"
            ):
                raise violation(
                    _P.DECLARED_CAST_CONTRACT_INVALID, "output_format changes the logical type."
                )
            self._same_numeric_domain()
        if self.sentinel_to_null is not None:
            try:
                self.sentinel_to_null.decoded(binary=self.parse_format.binary)
            except PydanticCustomError:
                raise
        return self

    def _same_numeric_domain(self) -> None:
        p, o = self.parse_format, self.output_format
        for attr in ("precision", "scale", "currency_code"):
            if hasattr(p, attr) and hasattr(o, attr) and getattr(p, attr) != getattr(o, attr):
                raise violation(
                    _P.DECLARED_CAST_CONTRACT_INVALID,
                    f"output_format {attr} differs from parse_format.",
                )

    @property
    def binary_input(self) -> bool:
        return bool(self.parse_format.binary)

    def to_payload(self) -> dict[str, Any]:
        """Canonical JSON-compatible form (sorted by the serializer, defaults made explicit)."""
        return {
            "logical_type": self.logical_type,
            "parse_format": self.parse_format.model_dump(),
            "sentinel_to_null": None
            if self.sentinel_to_null is None
            else self.sentinel_to_null.model_dump(),
            "error_policy": self.error_policy,
            "output_format": None
            if self.output_format is None
            else self.output_format.model_dump(),
        }


def build_contract(fields: dict[str, Any]) -> DeclaredColumnContractV1:
    """Contract from raw column fields; raises ``DeclaredCastContractError``."""
    try:
        return DeclaredColumnContractV1.model_validate(fields)
    except ValidationError as exc:
        code, message = first_code(exc)
        raise DeclaredCastContractError(code, message) from None


CONTRACT_FIELDS = (
    "logical_type",
    "parse_format",
    "sentinel_to_null",
    "error_policy",
    "output_format",
)


def date_shift_owns_declared_format(
    *, nested: bool, logical_type: Any, has_parse_format: bool
) -> bool:
    """Whether a ``date_shift`` column takes its format from its own declared parse format.

    True only for a top-level column that declares ``logical_type: date`` with a ``parse_format``.
    A nested child never qualifies: it runs on the parent's text leaves, so a parent's declared
    contract says nothing about the child's cells. Compile and the handler backstop both call this,
    each supplying what it knows (config fields, or the plan's declared column set).
    """
    return not nested and logical_type == "date" and has_parse_format


class ProtectedQuarantineConfig(BaseModel):
    """The one top-level protected-quarantine declaration. There is deliberately no path or key."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schema_version: Literal[1]
    access_policy: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}$")
    retention_seconds: int = Field(ge=1, le=31_536_000)
    max_rows: int = Field(ge=1, le=100_000_000)
    max_bytes: int = Field(ge=1, le=1 << 40)
    required_protection: Literal["encrypted"]


def declared_provider_config_items(
    strategy: str, column_entry: Mapping[str, Any]
) -> tuple[tuple[str, Any], ...]:
    """The sorted `provider_config` items a column carries once its F06 declaration is applied.

    A declared integer `bucketize` column keeps its integral result typed, so the flag rides in
    the provider config. The plan compiler and every config-side gate read this one projection,
    so a route that has only the config sees what the compiled plan sees."""
    raw = column_entry.get("provider_config", {})
    items = list(raw.items()) if isinstance(raw, dict) else []
    if strategy == "bucketize" and column_entry.get("logical_type") == "integer":
        items.append(("declared_integer_output", True))
    return tuple(sorted(items))


# The types whose cast gives one Arrow type on every chunk. A decimal or a currency rebuilds its
# precision per chunk (`chunk_stability`), so it stays resident.
# Tuples, not sets: the config is raw here and a value need not be hashable.
ONE_TYPE = ("string", "integer", "date")
# The `error_policy` values that keep every row: the default, `fail` and `null`.
_KEEPS_ROWS = (None, "fail", "null")


def declared_needs_resident(config: Mapping[str, Any]) -> bool:
    """Whether some declared column keeps the run's output resident.

    A sink stages every chunk and commits once, at the end of the run, so a value that fails on a
    late row publishes nothing, and `error_policy: null` counts the same in any split. What still
    needs the whole output: quarantine, which removes rows and seals them; an ``output_format``,
    which renders after masking; and a type that is not one Arrow type on every chunk. Reads the
    config alone, and admits only the values it names."""
    for table in config.get("tables") or ():
        columns = table.get("columns") if isinstance(table, Mapping) else None
        for column in columns or ():
            if not isinstance(column, Mapping) or column.get("logical_type") is None:
                continue
            if (
                column["logical_type"] not in ONE_TYPE
                or column.get("error_policy") not in _KEEPS_ROWS
                or column.get("output_format") is not None
            ):
                return True
    return False
