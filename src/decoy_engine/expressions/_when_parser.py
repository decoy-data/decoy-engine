"""Closed parser for the public `ColumnConfig.when` predicate.

Pattern: Lark LALR closed grammar (`when_grammar.lark`), the same sandbox shape as
`_lark_parser` for derived/case_when. The security boundary is the grammar: it admits
only comparisons of one column and one literal, `in`/`not in` over a literal list, and
`and`/`or`/`not` with parentheses. This module never evaluates anything; the pandas
oracle still evaluates a validated predicate with `DataFrame.eval` (numexpr, empty
scopes), and the native route reuses that same function for its row mask.

Reserved names: pandas eval resolves some identifiers to something other than a
column (numexpr function names, `inf`, `index`, the keywords). Accepting them as
column references would give a mask that silently ignores the column, so the config is
refused instead. `RESERVED_NAMES` is a frozen list pinned against numexpr's and pandas'
live sets by tests.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Union

import lark

from decoy_engine import reasons
from decoy_engine.contracts.value_kind import WrittenFloat, has_long_exponent
from decoy_engine.errors import DecoyError, ValidationError

WHEN_OUTSIDE_GRAMMAR_CODE = reasons.config.WHEN_OUTSIDE_CLOSED_GRAMMAR
WHEN_MASKED_REFERENCE_CODE = reasons.config.WHEN_MASKED_REFERENCE_UNSUPPORTED


@dataclass(frozen=True)
class WhenRefusalCodes:
    """One parser refusal, as each boundary reports it. `masked` selects the boundary's message."""

    config: str
    plan: str
    runtime: str
    masked: bool = False


# The one mapping from a parser refusal code (`ValidationError.code`) to the code each boundary
# raises: the config field validator, the plan compile check, the runtime gate and the envelope
# check. A boundary reads its code from here (`when_refusal_codes`), never from its own
# comparison, so a new refusal is one row. Pinned by tests/sentry/defects/test_when_refusal_codes.py.
WHEN_REFUSALS: dict[str, WhenRefusalCodes] = {
    WHEN_OUTSIDE_GRAMMAR_CODE: WhenRefusalCodes(
        config=reasons.config.WHEN_OUTSIDE_CLOSED_GRAMMAR,
        plan=reasons.plan.WHEN_OUTSIDE_CLOSED_GRAMMAR,
        runtime=reasons.runtime.WHEN_OUTSIDE_CLOSED_GRAMMAR,
    ),
    WHEN_MASKED_REFERENCE_CODE: WhenRefusalCodes(
        config=reasons.config.WHEN_MASKED_REFERENCE_UNSUPPORTED,
        plan=reasons.plan.WHEN_MASKED_REFERENCE_UNSUPPORTED,
        runtime=reasons.runtime.WHEN_MASKED_REFERENCE_UNSUPPORTED,
        masked=True,
    ),
}


def when_refusal_codes(exc: ValidationError) -> WhenRefusalCodes:
    """The boundary codes for a `parse_when` refusal; any other code reads as outside the grammar."""
    return WHEN_REFUSALS.get(exc.code or "", WHEN_REFUSALS[WHEN_OUTSIDE_GRAMMAR_CODE])


_GRAMMAR_PATH = Path(__file__).parent / "when_grammar.lark"
_PARSER = lark.Lark(
    _GRAMMAR_PATH.read_text(encoding="utf-8"),
    parser="lalr",
    # A basic lexer reads `ory` or `notin` as one identifier, as Python's tokenizer does;
    # the contextual lexer would split a keyword off the front and accept text pandas rejects.
    lexer="basic",
    maybe_placeholders=False,
)

_MAX_EXPR_LENGTH = 4096
_MAX_NESTING_DEPTH = 50
# pandas eval fails well above these (64 string terms: too many numexpr inputs; 164 numeric
# terms: recursion; 200 stacked `not`), so the grammar never accepts what the oracle cannot run.
_MAX_COMPARISONS = 32
_MAX_TREE_DEPTH = 50
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1
_INTEGER_CHARS = frozenset("-0123456789")

# The nine words held back for later grammar. pandas eval would read them as columns, so the
# refusal reason must not say otherwise.
_GRAMMAR_HELD_NAMES = frozenset(
    {"null", "true", "false", "between", "like", "ilike", "matches", "startswith", "endswith"}
)

# numexpr.expressions.functions (48 names), pandas' DEFAULT_GLOBALS, the names pandas eval
# resolves from the frame itself, the Python keywords, and nine words held back for later
# grammar (`null`, `true`, `false`, `between`, `like`, `ilike`, `matches`, `startswith`,
# `endswith`). Frozen on purpose: `type` (a 3.12 soft keyword) is listed on every interpreter
# so validation does not depend on the running Python.
RESERVED_NAMES: frozenset[str] = frozenset(
    {
        # numexpr function names
        "abs", "arccos", "arccosh", "arcsin", "arcsinh", "arctan", "arctan2", "arctanh",
        "ceil", "complex", "conj", "contains", "copy", "copysign", "cos", "cosh", "exp",
        "expm1", "floor", "fmod", "hypot", "imag", "isfinite", "isinf", "isnan", "log",
        "log10", "log1p", "log2", "max", "maximum", "min", "minimum", "nextafter",
        "ones_like", "prod", "real", "round", "sign", "signbit", "sin", "sinh", "sqrt",
        "sum", "tan", "tanh", "trunc", "where",
        # pandas eval default globals and frame-level names
        "Timestamp", "datetime", "True", "False", "list", "tuple", "inf", "Inf",
        "nan", "NaN", "NaT", "index", "columns",
        # Python keywords and soft keywords
        "None", "and", "as", "assert", "async", "await", "break", "class", "continue",
        "def", "del", "elif", "else", "except", "finally", "for", "from", "global", "if",
        "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise",
        "return", "try", "while", "with", "yield", "match", "case", "_", "type",
    }
) | _GRAMMAR_HELD_NAMES  # fmt: skip

Scalar = Union[int, float, str, bool]  # noqa: UP007 -- evaluated at import on 3.10

WhenPhase = Literal["source", "masked"]
# The only two words that may prefix a column before a dot. `source` is the original value and
# `masked` the value after masking (refused in V1). Neither is a keyword: a column named
# `source` still reads bare. Pinned by tests/sentry/defects/test_when_reserved_names.py.
_PHASES: frozenset[str] = frozenset({"source", "masked"})


@dataclass(frozen=True, order=True)
class WhenRead:
    """One column a predicate reads, and the phase of its value."""

    column: str
    phase: WhenPhase = "source"


@dataclass(frozen=True)
class Compare:
    ref: str
    op: str
    value: Scalar
    # True when the literal was written first (`'a' == s`).
    literal_first: bool = False
    phase: WhenPhase = "source"


@dataclass(frozen=True)
class InList:
    ref: str
    values: tuple[Scalar, ...]
    negated: bool = False
    phase: WhenPhase = "source"


@dataclass(frozen=True)
class Not:
    operand: WhenExpr


@dataclass(frozen=True)
class BoolOp:
    op: Literal["and", "or"]
    operands: tuple[WhenExpr, ...]


WhenExpr = Union[Compare, InList, Not, BoolOp]  # noqa: UP007


class _RejectError(DecoyError):
    """A construct the closed grammar refuses; carries the reason for the config error.

    `masked` marks a `masked.` reference: valid grammar that V1 does not evaluate, reported
    under its own code.
    """

    def __init__(self, reason: str, *, masked: bool = False) -> None:
        super().__init__(reason)
        self.masked = masked


def _name(token: Any) -> str:
    name = str(token)
    if name.startswith("__") or name.endswith("__"):
        raise _RejectError("dunder identifiers are not column references")
    if name in _GRAMMAR_HELD_NAMES:
        raise _RejectError(f"{name!r} is a reserved word of the when grammar; rename the column")
    if name in RESERVED_NAMES:
        raise _RejectError(f"{name!r} is reserved (pandas eval would not read it as a column)")
    return name


def _read(prefix: Any, token: Any, *, quoted: bool) -> WhenRead:
    """The `WhenRead` for `prefix.name` (or a bare name when `prefix` is None)."""
    if prefix is not None:
        word = str(prefix)
        if word not in _PHASES:
            raise _RejectError(
                "only `source.` or `masked.` may prefix a column; quote a column name that "
                "holds a dot with backticks"
            )
        if word == "masked":
            raise _RejectError(
                "a `masked.` reference in `when:` is planned for 1.x; V1 reads original values only",
                masked=True,
            )
    text = str(token)[1:-1] if quoted else str(token)
    return WhenRead(_name(text))


def _number(token: Any) -> int | float:
    text = str(token)
    if set(text) <= _INTEGER_CHARS:
        value = int(text)
        if not _INT64_MIN <= value <= _INT64_MAX:
            raise _RejectError("integer literal outside the int64 range")
        return value
    if has_long_exponent(text):
        raise _RejectError("float literal has an exponent out of range")
    number = WrittenFloat(text)
    if not math.isfinite(number):
        raise _RejectError("float literal is not finite")
    return number


class _Build(lark.Transformer):  # type: ignore[type-arg]
    def start(self, items: list[Any]) -> WhenExpr:
        expr: WhenExpr = items[0]
        return expr

    def or_expr(self, items: list[Any]) -> WhenExpr:
        return BoolOp("or", tuple(items))

    def and_expr(self, items: list[Any]) -> WhenExpr:
        return BoolOp("and", tuple(items))

    def not_op(self, items: list[Any]) -> WhenExpr:
        return Not(items[0])

    def bare_ref(self, items: list[Any]) -> WhenRead:
        return _read(None, items[0], quoted=False)

    def quoted_ref(self, items: list[Any]) -> WhenRead:
        return _read(None, items[0], quoted=True)

    def prefixed_ref(self, items: list[Any]) -> WhenRead:
        return _read(items[0], items[1], quoted=False)

    def prefixed_quoted_ref(self, items: list[Any]) -> WhenRead:
        return _read(items[0], items[1], quoted=True)

    def col_first(self, items: list[Any]) -> WhenExpr:
        return Compare(items[0].column, str(items[1]), items[2], phase=items[0].phase)

    def lit_first(self, items: list[Any]) -> WhenExpr:
        return Compare(
            items[2].column, str(items[1]), items[0], literal_first=True, phase=items[2].phase
        )

    def in_op(self, items: list[Any]) -> WhenExpr:
        return InList(items[0].column, tuple(items[1]), phase=items[0].phase)

    def not_in_op(self, items: list[Any]) -> WhenExpr:
        return InList(items[0].column, tuple(items[1]), negated=True, phase=items[0].phase)

    def literal_list(self, items: list[Any]) -> list[Scalar]:
        return list(items)

    def number_lit(self, items: list[Any]) -> Scalar:
        return _number(items[0])

    def str_lit(self, items: list[Any]) -> Scalar:
        return str(items[0])[1:-1]

    def true_lit(self, _items: list[Any]) -> Scalar:
        return True

    def false_lit(self, _items: list[Any]) -> Scalar:
        return False


def _reject(reason: str) -> ValidationError:
    return ValidationError(
        f"when expression is outside the closed grammar: {reason}", code=WHEN_OUTSIDE_GRAMMAR_CODE
    )


def _reject_masked(reason: str) -> ValidationError:
    return ValidationError(reason, code=WHEN_MASKED_REFERENCE_CODE)


def parse_when(expr: str) -> WhenExpr:
    """Parse `expr` into a frozen AST, or raise `ValidationError(code="when_outside_closed_grammar")`.

    A `masked.` reference raises `ValidationError(code="when_masked_reference_unsupported")`
    instead: the grammar admits it, V1 does not evaluate it.

    The message names the position and the construct, never the expression text, and no
    exception chain or context is kept: Lark's diagnostics quote the offending text, so the
    error is raised after the handlers exit. A caller that logs the error, with its traceback,
    never logs a predicate that may embed data values.
    """
    if not isinstance(expr, str):
        raise _reject("the predicate must be a string")
    text = expr.strip()
    if not text:
        raise _reject("the predicate is empty")
    if "\n" in text or "\r" in text:
        # pandas eval reads a multi-line expression as a block of assignments.
        raise _reject("the predicate must be on one line")
    if len(text) > _MAX_EXPR_LENGTH:
        raise _reject(f"the predicate is longer than {_MAX_EXPR_LENGTH} characters")
    if text.count("(") > _MAX_NESTING_DEPTH:
        raise _reject(f"more than {_MAX_NESTING_DEPTH} parentheses")
    # The reason is chosen inside the handlers but raised after they exit: raising inside an
    # `except` would leave the Lark error on `__context__`, and its message quotes the text.
    masked = False
    try:
        tree = _PARSER.parse(text)
        built: WhenExpr = _Build().transform(tree)
        _check_size(built)
        return built
    except lark.exceptions.VisitError as exc:
        orig = exc.orig_exc
        # Any other transformer failure carries its own message, which can quote the text.
        reason = str(orig) if isinstance(orig, _RejectError) else "the predicate does not parse"
        masked = isinstance(orig, _RejectError) and orig.masked
    except lark.exceptions.UnexpectedInput as exc:
        reason = f"unexpected input at position {getattr(exc, 'pos_in_stream', '?')}"
    except lark.exceptions.LarkError:
        reason = "the predicate does not parse"
    except RecursionError:
        reason = "the predicate is nested too deeply"
    raise _reject_masked(reason) if masked else _reject(reason)


@lru_cache(maxsize=1024)
def parse_when_cached(expr: str) -> WhenExpr:
    """`parse_when` memoized per expression string, for the per-chunk and per-call re-checks.

    Only successful parses are cached (an exception is never stored), so a rejected predicate
    is re-parsed and re-raised each time, which costs nothing on a path that is already failing.
    """
    return parse_when(expr)


def validate_envelope_when(envelope: Any) -> None:
    """Raise `ValidationError(when_outside_closed_grammar)` for any seed `when` outside the grammar.

    Walks the whole seed envelope, every table and every column, whether or not a given seed
    will reach the scalar gate (FK-resolved and composite nodes, tables with no supplied source).
    `None` means no gate; anything else, including a blank or non-string value, must parse. The
    message names the table and column only, never the predicate.
    """
    for table, table_seed in envelope.per_table:
        for column, seed in table_seed.per_column:
            when = seed.when
            if when is None:
                continue
            try:
                if isinstance(when, str):
                    parse_when_cached(when)
                else:
                    parse_when(when)
                continue
            except ValidationError as exc:
                refusal = exc
            raise _envelope_refusal(refusal, table, column)


def _envelope_refusal(refusal: ValidationError, table: object, column: object) -> ValidationError:
    """The envelope error for a parser refusal; the code is the refusal's row in `WHEN_REFUSALS`."""
    codes = when_refusal_codes(refusal)
    path = f"tables.{table}.columns.{column}.when"
    if codes.masked:
        return ValidationError(
            f"the when predicate of table {table!r} column {column!r} reads a `masked.` "
            "value; V1 reads original values only",
            path=path,
            code=codes.config,
        )
    return ValidationError(
        f"the when predicate of table {table!r} column {column!r} is outside the closed grammar",
        path=path,
        code=codes.config,
    )


def validate_plan_when(plan: Any) -> None:
    """`validate_envelope_when` over a compiled `Plan`; runs before any handler, sink or provider."""
    validate_envelope_when(plan.seed_envelope)


def _check_size(ast: WhenExpr) -> None:
    """Reject a predicate with more comparisons or deeper nesting than pandas eval can run."""
    comparisons = 0
    stack: list[tuple[WhenExpr, int]] = [(ast, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > _MAX_TREE_DEPTH:
            raise _reject(f"the predicate nests more than {_MAX_TREE_DEPTH} levels")
        if isinstance(node, (Compare, InList)):
            comparisons += 1
            if comparisons > _MAX_COMPARISONS:
                raise _reject(f"the predicate has more than {_MAX_COMPARISONS} comparisons")
        elif isinstance(node, Not):
            stack.append((node.operand, depth + 1))
        else:
            stack.extend((operand, depth + 1) for operand in node.operands)


def when_leaves(ast: WhenExpr) -> Iterator[Compare | InList]:
    """Every comparison and membership test of a parsed predicate, as written, left to right."""
    stack: list[WhenExpr] = [ast]
    while stack:
        node = stack.pop()
        if isinstance(node, (Compare, InList)):
            yield node
        elif isinstance(node, Not):
            stack.append(node.operand)
        else:
            stack.extend(reversed(node.operands))


def leaf_literals(leaf: Compare | InList) -> tuple[Scalar, ...]:
    """The literals one leaf compares its column with."""
    return leaf.values if isinstance(leaf, InList) else (leaf.value,)


def when_column_refs(ast: WhenExpr) -> tuple[WhenRead, ...]:
    """The columns a parsed predicate reads, with their phase, sorted and de-duplicated.

    The one producer of `WhenRead`: every consumer (admission, the row masks, the gate, the
    read sets) takes this type, so a name set and a read set cannot be compared by mistake.
    """
    return tuple(sorted({WhenRead(leaf.ref, leaf.phase) for leaf in when_leaves(ast)}))


def when_columns(when: object) -> dict[str, tuple[Scalar, ...]] | None:
    """The columns the predicate `when` reads, each with the literals it is compared with; `None`
    when the text is outside the closed grammar.

    The one parse of a `when:` for the planner's reads and the starter's text decision, so a quoted
    or `source.` name is read the same way in both."""
    try:
        return when_literals_by_ref(parse_when(str(when)))
    except ValidationError:
        return None


def when_literals_by_ref(ast: WhenExpr) -> dict[str, tuple[Scalar, ...]]:
    """The literals each referenced column is compared with, in source order per column."""
    found: dict[str, tuple[Scalar, ...]] = {}
    for leaf in when_leaves(ast):
        found[leaf.ref] = found.get(leaf.ref, ()) + leaf_literals(leaf)
    return found


def alias_reads(ast: WhenExpr) -> tuple[WhenExpr, dict[str, WhenRead]]:
    """`ast` with every read renamed to a positional alias (`_w0`, `_w1`, ...), and the alias map.

    pandas eval cannot read `source.status` or a name with a dot the way the grammar means
    them, so the evaluator runs the aliased predicate on a frame built under the aliases. A
    predicate with no prefix and no quote gives the same mask as its raw text.
    """
    alias_of = {read: f"_w{i}" for i, read in enumerate(when_column_refs(ast))}

    def walk(node: WhenExpr) -> WhenExpr:
        if isinstance(node, (Compare, InList)):
            return replace(node, ref=alias_of[WhenRead(node.ref, node.phase)])
        if isinstance(node, Not):
            return Not(walk(node.operand))
        return BoolOp(node.op, tuple(walk(o) for o in node.operands))

    return walk(ast), {alias: read for read, alias in alias_of.items()}


def render_leaf(node: Compare | InList) -> str:
    """One comparison or membership test as text pandas eval reads (the ref is used as written)."""
    if isinstance(node, InList):
        return f"{node.ref} {'not in' if node.negated else 'in'} {list(node.values)!r}"
    if node.literal_first:
        return f"{node.value!r} {node.op} {node.ref}"
    return f"{node.ref} {node.op} {node.value!r}"


def render_when(ast: WhenExpr) -> str:
    """The whole predicate as text pandas eval reads, fully parenthesised.

    Meant for an aliased AST (`alias_reads`), whose refs are plain identifiers.
    """
    if isinstance(ast, (Compare, InList)):
        return render_leaf(ast)
    if isinstance(ast, Not):
        return f"(not {render_when(ast.operand)})"
    return "(" + f" {ast.op} ".join(render_when(o) for o in ast.operands) + ")"


__all__ = [
    "RESERVED_NAMES",
    "WHEN_MASKED_REFERENCE_CODE",
    "WHEN_OUTSIDE_GRAMMAR_CODE",
    "WHEN_REFUSALS",
    "BoolOp",
    "Compare",
    "InList",
    "Not",
    "WhenExpr",
    "WhenPhase",
    "WhenRead",
    "WhenRefusalCodes",
    "alias_reads",
    "leaf_literals",
    "parse_when",
    "parse_when_cached",
    "render_leaf",
    "render_when",
    "validate_envelope_when",
    "validate_plan_when",
    "when_column_refs",
    "when_columns",
    "when_leaves",
    "when_literals_by_ref",
    "when_refusal_codes",
]
