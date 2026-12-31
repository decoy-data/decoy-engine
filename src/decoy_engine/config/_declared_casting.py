"""Config adapters for the F06 declared-casting contract.

The contract itself (shapes, cohesion, reason codes) lives in ``decoy_engine.contracts.
declared_casting``; this module only translates its registered rejections into pydantic custom
errors so ``ValidationError.errors()[i]["type"]`` is the registered reason code.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic_core import PydanticCustomError

from decoy_engine import reasons
from decoy_engine.contracts.declared_casting import (
    CONTRACT_FIELDS,
    CURRENCY_EXAMPLE,
    DeclaredCastContractError,
    ExactSentinelSetV1,
    build_contract,
    format_ids,
    validate_format_spec,
)
from decoy_engine.safe_output import register_advice

_INVALID = reasons.plan.DECLARED_CAST_CONTRACT_INVALID
_PLAIN = re.compile(r"[A-Za-z0-9_./-]+")
LOGICAL_TYPES = ("string", "integer", "decimal", "date", "currency")
ERROR_POLICIES = ("fail", "null", "quarantine")


def _raise(exc: DeclaredCastContractError) -> PydanticCustomError:
    return PydanticCustomError(exc.code, exc.message or "declared contract is invalid.")


_PAIR = "logical_type and parse_format go together."
# One parse format per logical type that validates as written.
_EXAMPLES: dict[str, dict[str, Any]] = {
    "string": {"id": "string/exact/v1"},
    "integer": {"id": "integer/ascii/v1"},
    "decimal": {"id": "decimal/plain/v1", "precision": 12, "scale": 2},
    "date": {"id": "date/iso8601/v1"},
    "currency": CURRENCY_EXAMPLE,
}


def _written(spec: dict[str, Any]) -> str:
    """`spec` as a YAML mapping on one line. A value that YAML would not read back is quoted."""
    parts = (
        f"{key}: {value if isinstance(value, str) and _PLAIN.fullmatch(value) else json.dumps(value)}"
        for key, value in spec.items()
    )
    return "{" + ", ".join(parts) + "}"


def _advice_texts() -> dict[str, str]:
    """The fixed text for each refusal that says what to write, by the word the error carries."""
    texts = {
        f"parse_format:{logical}": f"{_PAIR} Add parse_format, for example "
        f"parse_format: {_written(example)}."
        for logical, example in _EXAMPLES.items()
    }
    for logical in _EXAMPLES:
        texts[f"logical_type:{logical}"] = f"{_PAIR} Add logical_type: {logical}."
    for logical, example in _EXAMPLES.items():
        texts[f"pair:{logical}"] = (
            f"{_PAIR} Add both, for example logical_type: {logical} with "
            f"parse_format: {_written(example)}."
        )
    for direction in ("parse", "output"):
        texts[f"formats:{direction}"] = (
            f"Unknown format id. The ids of {direction}_format are "
            f"{', '.join(format_ids(direction))}."
        )
    return texts


register_advice(_advice_texts())


def typed_format(value: Any, direction: str) -> Any:
    if value is None:
        return None
    try:
        return validate_format_spec(value, direction=direction)  # type: ignore[arg-type]
    except DeclaredCastContractError as exc:
        if exc.code != reasons.plan.DECLARED_CAST_FORMAT_UNKNOWN:
            raise _raise(exc) from None
        raise PydanticCustomError(
            exc.code, exc.message or "format id is unknown.", {"advice": f"formats:{direction}"}
        ) from None


def typed_sentinel(value: Any) -> Any:
    if value is None or isinstance(value, ExactSentinelSetV1):
        return value
    if not isinstance(value, dict):
        raise PydanticCustomError(
            reasons.plan.DECLARED_CAST_SENTINEL_CONFIG_INVALID,
            "sentinel_to_null must be a mapping.",
        )
    try:
        return ExactSentinelSetV1.model_validate(value)
    except Exception as exc:  # pydantic ValidationError carrying a registered type
        errors = getattr(exc, "errors", None)
        for err in errors() if errors else ():
            if reasons.is_registered(err["type"]):
                raise PydanticCustomError(err["type"], err["msg"]) from None
        raise PydanticCustomError(
            reasons.plan.DECLARED_CAST_SENTINEL_CONFIG_INVALID, "sentinel_to_null is invalid."
        ) from None


def closed_choice(value: Any, choices: tuple[str, ...], what: str) -> Any:
    if value is None:
        return None
    if not isinstance(value, str) or value not in choices:
        raise PydanticCustomError(_INVALID, f"{what} must be one of {', '.join(choices)}.")
    return value


def _missing_advice(present: dict[str, Any]) -> str:
    """Which of the two settings to add. A format that was validated names its own type; one
    that no column can declare (`boolean`) leaves the choice to the pair."""
    if "logical_type" in present:
        return f"parse_format:{present['logical_type']}"
    logical = getattr(present.get("parse_format"), "logical", None)
    if logical in _EXAMPLES:
        return f"logical_type:{logical}"
    written = getattr(present.get("output_format"), "logical", None)
    return f"pair:{written if written in _EXAMPLES else 'integer'}"


def check_column(column: Any) -> str | None:
    """Prove a column's five optional fields form one cohesive contract (or are all unset).

    Returns the policy to apply when the column declared a contract without one (`fail`), else
    None; the caller assigns it, so this check never mutates its input."""
    present = {k: getattr(column, k) for k in CONTRACT_FIELDS if getattr(column, k) is not None}
    if not present:
        return None
    if "logical_type" not in present or "parse_format" not in present:
        raise PydanticCustomError(
            _INVALID,
            "logical_type and parse_format are required together.",
            {"advice": _missing_advice(present)},
        )
    try:
        build_contract({**present, "error_policy": present.get("error_policy", "fail")})
    except DeclaredCastContractError as exc:
        raise _raise(exc) from None
    return "fail" if column.error_policy is None else None


def require_protected_block(config: Any) -> None:
    """A column that quarantines needs the one top-level protected-quarantine declaration."""
    if config.protected_quarantine is not None:
        return
    for table in config.tables:
        for col in getattr(table, "columns", None) or ():
            if getattr(col, "error_policy", None) == "quarantine":
                raise PydanticCustomError(
                    _INVALID, "error_policy quarantine requires a protected_quarantine block."
                )


def recover_serialization_schema(core_schema: Any, handler: Any) -> Any:
    """Field-enumerating JSON schema for a model whose wrap serializer hides it.

    A wrap serializer makes pydantic report the serialization schema as a generic object. The
    serializer sits on the model schema, which `after` validators wrap, so it is stripped down the
    whole wrapper chain before asking the handler again.
    """
    schema = handler(core_schema)
    if "properties" in schema or "$ref" in schema:
        return schema
    stripped = {k: v for k, v in core_schema.items() if k != "serialization"}
    inner = stripped.get("schema")
    while isinstance(inner, dict):
        inner = {k: v for k, v in inner.items() if k != "serialization"}
        stripped = {**stripped, "schema": inner}
        inner = inner.get("schema")
    return handler(stripped)
