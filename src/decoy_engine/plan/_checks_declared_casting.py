"""Pure, config-only compile of the F06 declared-casting contracts.

`compile_declared_casting_contract(config)` is the one validator: `build_run_context` calls it
before the source is profiled (so a config-only failure never reads data) and `compile_plan`
calls it again and stamps the result, which is deterministic and side-effect free. It proves each
declared column's contract is cohesive, that the masking strategy can produce what the output
formatter consumes, that fixed-width layouts agree with the declaration, and that relationship
endpoints share one equality domain. It never touches data and never mutates `config`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, config_refusal, config_root_position
from decoy_engine._safe_text import SafeText
from decoy_engine.config import generate_columns_of
from decoy_engine.contracts import (
    declared_casting as C,  # noqa: N812 -- short alias for the contract namespace
)
from decoy_engine.contracts.bucketize_width import resolve_bucketize_width
from decoy_engine.contracts.declared_dtype import STRING_FAMILY_PREFIXES
from decoy_engine.declared_casting import _catalog
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan._types import DeclaredCastingPlan, PlanDeclaredColumn, freeze_json

_P = reasons.plan
_DTYPE_FAMILY = {
    "integer": ("int", "uint"),
    "decimal": ("decimal",),
    "currency": ("decimal",),
    "date": ("date",),
    "string": STRING_FAMILY_PREFIXES,
}
# Strategies whose output type is proven for a declared column. Anything else is "unproven" and
# is rejected for a non-string logical type, so a typed formatter never re-parses a guess.
_STRING_ONLY_OUT = "string"


_KEY_WRITTEN_TWO_WAYS = SafeText.const(
    "The two columns of a link write the key in different ways. Give both the same output_format, "
    "or give neither one."
)


def strategy_output_logical(
    strategy: str, provider_config: Mapping[str, Any], logical: str
) -> str | None:
    """The logical type a masking strategy returns for a declared column, or None if unproven."""
    if strategy == "passthrough":
        return logical
    if strategy == "hash":
        return _STRING_ONLY_OUT
    if strategy == "top_code":
        # top_code reads exact integers and renders every cell as text.
        return _STRING_ONLY_OUT if logical == "integer" else None
    if strategy == "bucketize":
        if logical == "decimal":
            # An integer effective width gives an integer lower bound, rendered as text in every
            # format. Whether the decimal is narrow enough for float64 is the shape rule's call.
            return (
                _STRING_ONLY_OUT if type(resolve_bucketize_width(provider_config)) is int else None
            )
        if logical != "integer":
            return None
        fmt = str(provider_config.get("format", "lower")).lower()
        integral = type(resolve_bucketize_width(provider_config)) is int
        if fmt == "lower" and integral:
            return "integer"
        return _STRING_ONLY_OUT if fmt == "range" and integral else None
    if strategy == "date_shift":
        return "date" if logical == "date" else None
    return _STRING_ONLY_OUT if logical == "string" else None


def equality_domain(contract: C.DeclaredColumnContractV1) -> tuple[Any, ...]:
    """Values compare equal across lexical formats only within the same canonical domain."""
    p = contract.parse_format
    if contract.logical_type == "integer":
        return ("integer", p.signed, p.bit_width)
    if contract.logical_type in ("decimal", "currency"):
        return (contract.logical_type, p.precision, p.scale, getattr(p, "currency_code", None))
    return (contract.logical_type,)


def _fail(code: Any, path: str, message: str) -> PlanCompileError:
    return PlanCompileError(code=code, path=path, message=message)


def _declared_fields(col: Mapping[str, Any]) -> dict[str, Any]:
    return {k: col[k] for k in C.CONTRACT_FIELDS if col.get(k) is not None}


def _layout_columns(layout: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    return {c["name"]: c for c in (layout or {}).get("columns", ())}


# Physical kinds that can hand the boundary exact bytes. CSV and fixed-width records are text
# (the fixed-width reader UTF-8-decodes and pad-strips), so a byte contract cannot be honoured.
_BINARY_SOURCE_FORMATS = frozenset({"parquet"})


def _check_source(
    table: str,
    col_name: str,
    contract: C.DeclaredColumnContractV1,
    source: Mapping[str, Any] | None,
) -> None:
    path = f"tables.{table}.columns.{col_name}"
    if contract.binary_input and source and source.get("format") not in _BINARY_SOURCE_FORMATS:
        raise _fail(
            _P.DECLARED_CAST_CONTRACT_INVALID,
            path,
            "A binary COBOL contract needs a source that carries exact bytes; a text source cannot.",
        )
    if not source or source.get("format") != "fixed_width":
        return
    layout = source.get("layout") or {}
    if not layout.get("exact_record_width"):
        raise _fail(
            _P.DECLARED_CAST_CONTRACT_INVALID,
            path,
            "A fixed-width source feeding a declared column must set layout.exact_record_width.",
        )
    lay = _layout_columns(layout).get(col_name)
    if lay is None or lay.get("type", "str") != "str":
        raise _fail(
            _P.DECLARED_CAST_CONTRACT_INVALID,
            path,
            "A declared column must read its fixed-width field as str so the lexeme survives.",
        )


def _check_target(
    table: str,
    col_name: str,
    contract: C.DeclaredColumnContractV1,
    target: Mapping[str, Any] | None,
) -> None:
    if not target or target.get("format") != "fixed_width":
        return
    path = f"tables.{table}.columns.{col_name}"
    out = contract.output_format
    if out is None:
        raise _fail(
            _P.DECLARED_OUTPUT_WIDTH_UNKNOWN,
            path,
            "A fixed-width target needs an explicit output_format.",
        )
    width = _catalog.output_width(out)
    lay = _layout_columns(target.get("layout")).get(col_name)
    if width is None or lay is None or lay.get("width") != width:
        raise _fail(
            _P.DECLARED_OUTPUT_WIDTH_UNKNOWN,
            path,
            "The output width is not provably equal to the target layout width.",
        )
    if getattr(out, "width_unit", "code_points") == "bytes" and not out.binary:
        raise _fail(
            _P.DECLARED_CAST_DIRECTIVE_UNSUPPORTED,
            path,
            "The fixed-width writer measures code points; a byte width is not admitted.",
        )


def compile_declared_casting_contract(config: Mapping[str, Any]) -> DeclaredCastingPlan | None:
    """Validate and freeze every declared column, or return None when there are none."""
    columns: list[PlanDeclaredColumn] = []
    contracts: dict[tuple[str, str], C.DeclaredColumnContractV1] = {}
    needs_quarantine = False
    sources, targets = config.get("sources") or {}, config.get("targets") or {}
    for table in config.get("tables") or ():
        if not isinstance(table, Mapping):
            continue
        tname = table.get("name", "?")
        for gen in generate_columns_of(table):
            if isinstance(gen, Mapping) and any(gen.get(k) is not None for k in C.CONTRACT_FIELDS):
                raise _fail(
                    _P.DECLARED_CAST_CONTRACT_INVALID,
                    f"tables.{tname}",
                    "Generation columns cannot declare parsing.",
                )
        for col in table.get("columns") or ():
            if not isinstance(col, Mapping):
                continue
            fields = _declared_fields(col)
            if not fields:
                continue
            cname = col.get("name", "?")
            path = f"tables.{tname}.columns.{cname}"
            try:
                contract = C.build_contract(fields)
            except C.DeclaredCastContractError as exc:
                raise _fail(exc.code, path, reasons.lookup(exc.code)[0].summary) from None
            _check_column(path, col, contract)
            _check_source(tname, cname, contract, sources.get(tname))
            _check_target(tname, cname, contract, targets.get(tname))
            needs_quarantine |= contract.error_policy == "quarantine"
            contracts[(tname, cname)] = contract
            columns.append(
                PlanDeclaredColumn(
                    table=tname,
                    column=cname,
                    strategy=col.get("strategy", ""),
                    contract=freeze_json(contract.to_payload()),
                )
            )
    if not columns:
        return None
    quarantine = config.get("protected_quarantine")
    if needs_quarantine and not quarantine:
        raise _fail(
            _P.DECLARED_CAST_CONTRACT_INVALID,
            "protected_quarantine",
            "error_policy quarantine requires a protected_quarantine block.",
        )
    _check_relationships(config, contracts)
    columns.sort(key=lambda c: (c.table, c.column))
    return DeclaredCastingPlan(
        catalog_version=C.CATALOG_VERSION,
        columns=tuple(columns),
        quarantine=freeze_json(dict(quarantine)) if quarantine else None,
    )


def _check_column(path: str, col: Mapping[str, Any], contract: C.DeclaredColumnContractV1) -> None:
    dtype = col.get("dtype")
    if dtype is not None:
        families = _DTYPE_FAMILY[contract.logical_type]
        if not str(dtype).lower().startswith(families):
            raise _fail(
                _P.DECLARED_TYPE_STRATEGY_INCOMPATIBLE,
                path,
                "dtype conflicts with the declared logical_type.",
            )
    strategy = col.get("strategy", "")
    provider_config = col.get("provider_config") or {}
    if strategy == "date_shift" and provider_config.get("date_format"):
        raise _fail(
            _P.DECLARED_CAST_CONTRACT_INVALID,
            path,
            "date_shift.date_format and a declared parse_format conflict; declare the format once.",
        )
    produced = strategy_output_logical(strategy, provider_config, contract.logical_type)
    if produced is None:
        raise _fail(
            _P.DECLARED_TYPE_STRATEGY_INCOMPATIBLE,
            path,
            "The strategy's output type is not proven for this declared column.",
        )
    out = contract.output_format
    if (
        out is not None
        and out.logical != produced
        and not (produced == "currency" and out.logical == "currency")
    ):
        raise _fail(
            _P.DECLARED_TYPE_STRATEGY_INCOMPATIBLE,
            path,
            "The output_format cannot render the strategy's output.",
        )


def _check_relationships(
    config: Mapping[str, Any], contracts: Mapping[tuple[str, str], C.DeclaredColumnContractV1]
) -> None:
    for rel in config.get("relationships") or ():
        parent, children = rel.get("parent") or {}, rel.get("children") or ()
        pairs: list[Any] = [
            ((parent.get("table"), pc), (child.get("table"), cc))
            for child in children
            for pc, cc in zip(parent.get("columns", ()), child.get("columns", ()), strict=False)
        ]
        for left, right in pairs:
            a, b = contracts.get(left), contracts.get(right)
            if a is None and b is None:
                continue
            if a is None or b is None or equality_domain(a) != equality_domain(b):
                raise _fail(
                    _P.DECLARED_TYPE_STRATEGY_INCOMPATIBLE,
                    f"relationships.{left[0]}.{left[1]}",
                    "Relationship endpoints must share one declared equality domain.",
                )
            if a.output_format != b.output_format:
                # The child takes the parent's written text, so its own format would not apply to it.
                at = config_root_position("tables", Name(right[0]), "columns", Name(right[1]))
                raise refusal_error(
                    reasons.plan.DECLARED_TYPE_STRATEGY_INCOMPATIBLE,
                    config_refusal(at, Problem.MISMATCH),
                    text=_KEY_WRITTEN_TWO_WAYS,
                    reference=f"{left[0]}.{left[1]}",
                )
