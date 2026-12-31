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
    PARSE_EXAMPLES,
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
        for logical, example in PARSE_EXAMPLES.items()
    }
    for logical in PARSE_EXAMPLES:
        texts[f"logical_type:{logical}"] = f"{_PAIR} Add logical_type: {logical}."
    for logical, example in PARSE_EXAMPLES.items():
        texts[f"pair:{logical}"] = (
            f"{_PAIR} Add both, for example logical_type: {logical} with "
            f"parse_format: {_written(example)}."
        )
    for logical, example in PARSE_EXAMPLES.items():
        written = f"logical_type: {logical} with parse_format: {_written(example)}"
        texts[f"replace:parse_format:{logical}"] = (
            "parse_format holds a format that a declared column does not take. Replace it: "
            f"{written}."
        )
        texts[f"replace:output_format:{logical}"] = (
            "output_format holds a format that a declared column does not take. Remove "
            f"output_format, and give {written}."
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
        reasons.plan.DECLARED_CAST_FORMAT_UNKNOWN,
        "format id is unknown or retired.",
        {"advice": f"formats:{direction}"},
    )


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


def _missing_advice(present: dict[str, Any]) -> dict[str, Any]:
    """The error context that says what to write: the word of the advice and, for a suggested
    parse format, the numbers it must share with the output format that is there."""
    parsed = getattr(present.get("parse_format"), "logical", None)
    written = present.get("output_format")
    rendered = getattr(written, "logical", None)
    logical = present.get("logical_type") or next(
        (found for found in (parsed, rendered) if found in PARSE_EXAMPLES), "integer"
    )
    if parsed is not None and parsed not in PARSE_EXAMPLES:
        word = f"replace:parse_format:{logical}"
    elif rendered is not None and rendered not in PARSE_EXAMPLES:
        word = f"replace:output_format:{logical}"
    elif "logical_type" in present:
        word = f"parse_format:{logical}"
    elif parsed is not None:
        word = f"logical_type:{parsed}"
    else:
        word = f"pair:{logical}"
    shared = ("precision", "scale", "currency_code")
    return {"advice": word} | {
        key: getattr(written, key) for key in shared if getattr(written, key, None) is not None
    }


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
            _missing_advice(present),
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
