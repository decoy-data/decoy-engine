"""Config adapters for the F06 declared-casting contract.

The contract itself (shapes, cohesion, reason codes) lives in ``decoy_engine.contracts.
declared_casting``; this module only translates its registered rejections into pydantic custom
errors so ``ValidationError.errors()[i]["type"]`` is the registered reason code.
"""

from __future__ import annotations

import json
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
from decoy_engine.safe_output import Advice

_INVALID = reasons.plan.DECLARED_CAST_CONTRACT_INVALID
LOGICAL_TYPES = ("string", "integer", "decimal", "date", "currency")
ERROR_POLICIES = ("fail", "null", "quarantine")


def _raise(exc: DeclaredCastContractError) -> PydanticCustomError:
    return PydanticCustomError(exc.code, exc.message or "declared contract is invalid.")


_PAIR = "logical_type and parse_format go together."


def _written(spec: dict[str, Any]) -> str:
    """`spec` as a YAML mapping on one line. Every value but the format id is quoted, so YAML
    reads a word such as OFF back as text."""
    parts = (f"{key}: {value if key == 'id' else json.dumps(value)}" for key, value in spec.items())
    return "{" + ", ".join(parts) + "}"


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
        {
            "advice": Advice(
                f"Unknown format id. The ids of {direction}_format are "
                f"{', '.join(format_ids(direction))}."
            )
        },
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


def _missing_advice(present: dict[str, Any]) -> Advice:
    """What to write for a column that lacks `logical_type` or `parse_format`.

    The edit is built from what the column holds and then checked against the column contract:
    the message shows it only when the contract accepts the edited column."""
    parsed, rendered = present.get("parse_format"), present.get("output_format")
    keep_parsed = getattr(parsed, "logical", None) in PARSE_EXAMPLES
    keep_rendered = getattr(rendered, "logical", None) in PARSE_EXAMPLES
    given = present.get("logical_type")
    logical = given or next(
        (f.logical for f, keep in ((parsed, keep_parsed), (rendered, keep_rendered)) if keep),
        "integer",
    )
    edited = {**present, "logical_type": logical, "error_policy": "fail"}
    if rendered is not None and not keep_rendered:
        del edited["output_format"]
    example = None
    if not keep_parsed:
        example = dict(PARSE_EXAMPLES[logical])
        for key in ("precision", "scale", "currency_code"):
            if key in example and getattr(rendered, key, None) is not None:
                example[key] = getattr(rendered, key)
        edited["parse_format"] = example
    try:
        build_contract(edited)
    except DeclaredCastContractError:
        return Advice(_PAIR)

    steps = [_PAIR]
    if rendered is not None and not keep_rendered:
        steps.append(
            "Remove output_format, which holds a format that a declared column does not take."
        )
    named = "" if given else f"logical_type: {logical}"
    if example is None:
        steps.append(f"Add {named}.")
    else:
        written = f"parse_format: {_written(example)}"
        together = f"{named} with {written}" if named else written
        if parsed is not None:
            steps.append(
                "parse_format holds a format that a declared column does not take. "
                f"Replace it: {together}."
            )
        else:
            steps.append(f"Add {'both' if named else 'parse_format'}, for example {together}.")
    return Advice(" ".join(steps))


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
