"""The type rule of the `when:` predicate, for the free expressions of `filter` and `derive`.

Pandas evaluates these expressions, and its grammar is that of a Python expression with `&` and `|`
as `and` and `or` and with column names in backticks. So Python's own parser reads them here, and
only for judging: nothing is run. The rule judges a column against a literal, and arithmetic between
text and anything that is not text. Column against column, attributes and what no fact types are
left to the evaluator.
"""

from __future__ import annotations

import ast
import copy
import io
import itertools
import tokenize
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, NoReturn, TypeGuard, cast

import numpy as np

from decoy_engine.contracts.value_kind import (
    BOOL,
    NULL,
    NUMBER,
    STRING,
    WrittenFloat,
    compared_family_of_values,
    decoded,
    has_long_exponent,
)
from decoy_engine.expressions._exact_numbers import is_narrow_float, is_number, narrow_float_leaf
from decoy_engine.expressions._integer_steps import IntegerParts
from decoy_engine.expressions._transform_syntax import (
    GENERATE_ONLY,
    NOT_TEXT,
    as_pandas_reads_it,
    as_text,
    joins_text,
    unused_prefix,
    with_if_calls,
    without_backticks,
)
from decoy_engine.expressions._when_dates import column_leaf
from decoy_engine.expressions._when_parser import Compare, InList
from decoy_engine.expressions._when_types import WhenTypeMismatch, literal_problem
from decoy_engine.reasons import TypeProblem

FamilyOf = Callable[[str], "str | None"]
Families = Mapping[str, "str | None"]
Evaluate = Callable[[str, dict[str, Any]], Any]

_WORDS = {"&": "and", "|": "or"}


@dataclass(frozen=True)
class ParsedExpression:
    """An expression as Python reads it. `columns` maps a stand-in to the name in backticks."""

    body: ast.expr
    columns: Mapping[str, str] = field(default_factory=dict)
    long_exponent: bool = False

    def column(self, name: str) -> str:
        return self.columns.get(name, name)

    def names(self, part: ast.expr | None = None) -> list[str]:
        """The names that the expression, or a part of it, reads as values: every one but the name
        of a function that is called."""
        nodes = list(ast.walk(part or self.body))
        called = {id(n.func) for n in nodes if isinstance(n, ast.Call)}
        return [self.column(n.id) for n in nodes if isinstance(n, ast.Name) and id(n) not in called]


def parse_expression(text: str) -> ParsedExpression | None:
    """`text` parsed, or None when Python cannot read it: the evaluator refuses it then."""
    plain, columns = without_backticks(text.strip())
    try:
        read = list(tokenize.generate_tokens(io.StringIO(plain).readline))
        tokens = [
            (tokenize.NAME, _WORDS[token.string])
            if token.type == tokenize.OP and token.string in _WORDS
            else (token.type, token.string)
            for token in read
        ]
        written = tokenize.untokenize(with_if_calls(tokens)).strip()
        body = ast.parse(written, mode="eval").body
        for node in ast.walk(body):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                digits = ast.get_source_segment(written, node) or repr(node.value)
                node.value = WrittenFloat(digits.replace("_", ""))
        body = as_pandas_reads_it(body)
    except (SyntaxError, ValueError, tokenize.TokenError, RecursionError, MemoryError):
        return None
    long = any(t.type == tokenize.NUMBER and has_long_exponent(t.string) for t in read)
    return ParsedExpression(body, columns, long_exponent=long)


# The nodes whose names are known to be columns, or no names at all. Any other node may bind or hide
# a name, so `columns_read` declines it.
_READABLE = (
    *(ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Compare, ast.Call, ast.keyword, ast.Attribute),
    *(ast.Subscript, ast.Slice, ast.List, ast.Tuple, ast.Name, ast.Constant),
    *(ast.boolop, ast.operator, ast.unaryop, ast.cmpop, ast.expr_context),
)
# Names that pandas gives a meaning of its own when the frame has no such column.
EVALUATOR_NAMES = frozenset({"inf", "Inf", "index"})


def columns_read(text: str) -> frozenset[str] | None:
    """The names `text` reads as columns, or None when it cannot be told: the caller then takes every
    column as read. A function that is called is no column, and neither is a keyword. A bare name is in
    the NFKC form that Python gives it, and a name in backticks is exactly as written, as the
    evaluator binds them."""
    parsed = parse_expression(text)
    if parsed is None:
        return None
    for node in ast.walk(parsed.body):
        if not isinstance(node, _READABLE):
            return None
        if isinstance(node, ast.Constant) and isinstance(node.value, bytes):
            return None
    return frozenset(parsed.names())


_LISTS = (ast.List, ast.Tuple)
# A literal that is no text, number or truth value (`None`, `b'x'`), or a list item that is none.
_NO_VALUE = object()
# Stands for the result of `1 + 1`: only its type is judged, and the evaluator calculates it.
_ANY_NUMBER = 0


def _is_arithmetic(node: ast.expr) -> bool:
    """Whether `node` calculates with numbers only."""
    parts = (ast.BinOp, ast.UnaryOp, ast.Constant, ast.operator, ast.unaryop, ast.expr_context)
    calculates = any(isinstance(n, ast.BinOp) for n in ast.walk(node))
    return calculates and all(
        isinstance(n, parts)
        and (not isinstance(n, ast.Constant) or _constant_family(n.value) == NUMBER)
        for n in ast.walk(node)
    )


def _literals(node: ast.expr) -> tuple[Any, ...] | None:
    """The values of a literal, or of each item of a list, with `_NO_VALUE` for an item that has
    none. None for anything else."""
    if isinstance(node, _LISTS):
        return tuple(
            _ANY_NUMBER if _is_arithmetic(item) else _literal(item, other=_NO_VALUE)
            for item in node.elts
        )
    value = _literal(node, other=None)
    return None if value is None else (value,)


def _literal(node: ast.expr, *, other: Any) -> Any:
    """The value of one literal, or `other` for what is no literal."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.operand, ast.Constant):
        number = node.operand.value
        if isinstance(number, WrittenFloat) and isinstance(node.op, (ast.USub, ast.UAdd)):
            node = ast.Constant(-number if isinstance(node.op, ast.USub) else number)
    try:
        value = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return other
    return value if isinstance(value, (str, int, float)) else _NO_VALUE


class _Judge:
    """One walk over an expression: the family of each part, and the first problem met."""

    def __init__(self, parsed: ParsedExpression, family_of: FamilyOf) -> None:
        self._parsed = parsed
        self._family_of = family_of
        self.found: WhenTypeMismatch | None = None

    def _report(self, node: ast.expr, problem: TypeProblem) -> None:
        if self._parsed.names(node):
            self._refuse(node, problem)

    def _refuse(self, node: ast.expr, problem: TypeProblem) -> None:
        """A refusal that stands also where `node` reads no column."""
        if self.found is None:
            self.found = WhenTypeMismatch(next(iter(self._parsed.names(node)), ""), problem)

    def family(self, node: ast.expr) -> str | None:
        if isinstance(node, ast.Name):
            return self._family_of(self._parsed.column(node.id))
        if isinstance(node, ast.Constant):
            return _constant_family(node.value)
        if isinstance(node, ast.BoolOp):
            for value in node.values:
                self.family(value)
            return BOOL
        if isinstance(node, ast.UnaryOp):
            return self._unary(node)
        if isinstance(node, ast.BinOp):
            return self._arithmetic(node)
        if isinstance(node, ast.Compare):
            return self._comparison(node)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            return self._function(node)
        self._inside(node)
        return None

    def _inside(self, node: ast.AST) -> None:
        """Judge what stands inside a form whose own type is not known, such as a method call."""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self.family(child)
            else:
                self._inside(child)

    def _unary(self, node: ast.UnaryOp) -> str | None:
        held = self.family(node.operand)
        if isinstance(node.op, ast.Not):
            return BOOL
        if held == STRING:
            self._report(node.operand, TypeProblem.TEXT_IN_ARITHMETIC)
        return held if held in (NUMBER, BOOL) else None

    def _function(self, node: ast.Call) -> str | None:
        """The functions pandas has are those of numbers."""
        if cast("ast.Name", node.func).id in GENERATE_ONLY:
            self._refuse(node, TypeProblem.GENERATE_ONLY_FUNCTION)
            return None
        held = [self.family(argument) for argument in node.args]
        for keyword in node.keywords:
            self._inside(keyword)
        for argument, one in zip(node.args, held, strict=True):
            if one == STRING:
                self._report(argument, TypeProblem.TEXT_IN_ARITHMETIC)
        return NUMBER if held and all(one == NUMBER for one in held) else None

    def _arithmetic(self, node: ast.BinOp) -> str | None:
        left, right = self.family(node.left), self.family(node.right)
        joins = isinstance(node.op, ast.Add)
        if joins_text(node):  # `concat` never adds; the run checks a part of unknown type
            if {left, right} - {STRING, NULL, None}:
                self._refuse(node, TypeProblem.NUMBER_IN_TEXT)
            return STRING
        if joins and {left, right} in ({STRING}, {STRING, NULL}, {NULL}):
            return STRING  # a column without a value joins too: every result is missing
        for text, held, other, across in (
            (node.left, left, node.right, right),
            (node.right, right, node.left, left),
        ):
            if held != STRING or (joins and across is None):
                continue
            if any(isinstance(n, ast.Name) for n in ast.walk(text)):
                self._report(text, TypeProblem.TEXT_IN_ARITHMETIC)
            elif across == NUMBER:
                mixed = TypeProblem.NUMBER_IN_TEXT if joins else TypeProblem.NUMBER_WITH_TEXT
                self._report(other, mixed)
        return NUMBER if left == right == NUMBER else None

    def _comparison(self, node: ast.Compare) -> str:
        sides = [node.left, *node.comparators]
        held = [(side, self.family(side)) for side in sides]
        for left, right in itertools.pairwise(held):
            self._judge_columns(left, right)
            for (operand, family), (other, _) in ((left, right), (right, left)):
                values = _literals(other)
                if values is not None:
                    self._judge_literals(operand, family, values)
        return BOOL

    def _judge_columns(
        self, left: tuple[ast.expr, str | None], right: tuple[ast.expr, str | None]
    ) -> None:
        """Text beside a column of another type: every row has the same answer."""
        if not all(self._parsed.names(side) for side, _ in (left, right)):
            return
        for (text, held), (_, across) in ((left, right), (right, left)):
            if held == STRING and across not in (None, NULL, STRING):
                self._report(text, TypeProblem.TWO_COLUMNS)

    def _judge_literals(self, column: ast.expr, held: str | None, values: tuple[Any, ...]) -> None:
        for value in values:
            if value is _NO_VALUE:
                self._report(column, TypeProblem.NO_VALUE)
                return
            problem = literal_problem(held, value)
            if problem is not None:
                self._report(column, problem)


def _constant_family(value: object) -> str | None:
    if isinstance(value, bool):
        return BOOL
    if isinstance(value, (int, float)):
        return NUMBER
    return STRING if isinstance(value, str) else None


def expression_type_mismatch(
    parsed: ParsedExpression, family_of: FamilyOf
) -> WhenTypeMismatch | None:
    """The first place where the expression meets two types, or None. A number that no type can hold
    is refused first, wherever it stands."""
    if parsed.long_exponent:
        return WhenTypeMismatch(next(iter(parsed.names()), ""), TypeProblem.LONG_EXPONENT)
    judge = _Judge(parsed, family_of)
    judge.family(parsed.body)
    return judge.found


def expression_family(parsed: ParsedExpression, family_of: FamilyOf) -> str | None:
    """What the result of the expression holds, or None when it is not known."""
    return _Judge(parsed, family_of).family(parsed.body)


def copied_column(op: Any) -> str | None:
    """The column that a `derive` copies as it is, else None."""
    parsed = parse_expression(op.expression) if op.op == "derive" else None
    if parsed is None or not isinstance(parsed.body, ast.Name):
        return None
    return parsed.column(parsed.body.id)


def families_after(op: Any, held: Families) -> dict[str, str | None]:
    """What each column holds after the transform `op`, when `held` says it before. Validation and
    the run walk the transforms with this one step."""
    after = dict(held)
    if op.op == "drop_column":
        for column in op.columns:
            after.pop(column, None)
    if op.op == "derive":
        parsed = parse_expression(op.expression)
        after[op.column] = None if parsed is None else expression_family(parsed, held.get)
    return after


class ExpressionBinder(ast.NodeTransformer):
    """Rewrites an expression onto a frame of its own.

    Each column it reads, each test of a timestamp column and each joined text becomes a column of
    that frame under a reserved name, which no name in the expression can have. So a source label
    never meets a name made here, and a value made here is never read as part of the expression.

    A test that reads a column with a missing marker of its own (every dtype that is not a NumPy
    one) is evaluated by itself, and each blank in its answer is settled: only `!=` and `not in`
    are true for a blank. So `and`, `or` and `not` combine plain True and False only. `evaluate`
    runs one expression over the columns it is given. `known` gives what a column holds where the
    source says it, which the values of an all-blank column do not; `refuse` raises for the rest."""

    def __init__(
        self,
        parsed: ParsedExpression,
        frame: Any,
        evaluate: Evaluate,
        known: Families,
        refuse: Callable[[WhenTypeMismatch], NoReturn],
    ) -> None:
        self._parsed = parsed
        self._evaluate = evaluate
        self._raw = {name: frame[name] for name in _columns_read(parsed, frame)}
        self._plain = {name: decoded(column) for name, column in self._raw.items()}
        self.families = {
            n: known.get(n) or compared_family_of_values(c) for n, c in self._plain.items()
        }
        self._judge = _Judge(parsed, self.families.get)
        self._integers = IntegerParts(
            {name: self._plain.get(parsed.column(name)) for name in _bare_names(parsed.body)},
            frame.index,
            self._evaluated,
        )
        self._prefix = unused_prefix("_v", ast.unparse(parsed.body))
        self.bound: dict[str, Any] = {}
        self._refuse = refuse

    def expression(self, *, test: bool) -> tuple[str, bool]:
        """The expression over the reserved names of `bound`, and whether it is one of them (a join, a
        test or a column alone), so nothing is left to evaluate: the evaluator copies no text and no
        date. `test` says that the result chooses rows."""
        body = copy.deepcopy(self._parsed.body)
        body = self._truth(body) if test else self.visit(body)
        whole = isinstance(body, ast.Name) and body.id in self.bound
        return ast.unparse(body), whole

    def _bind(self, value: Any) -> ast.expr:
        name = f"{self._prefix}{len(self.bound)}"
        self.bound[name] = value
        return ast.Name(name, ast.Load())

    def _evaluated(self, node: ast.expr) -> Any:
        """The result of a part that is evaluated by itself, or None when it reads no column."""
        part = self.visit(copy.deepcopy(node))
        read = self._reads(part)
        if isinstance(part, ast.Name) or not read:
            return read.get(getattr(part, "id", ""))
        return self._evaluate(ast.unparse(part), read)

    def visit_Name(self, node: ast.Name) -> ast.expr:
        name = self._parsed.column(node.id)
        if name not in self._raw:
            return node
        column = self._raw[name]
        copied = node.id == getattr(self._parsed.body, "id", None)  # the column alone, as it is
        return self._bind(column if copied else self._integers.widened(node.id, column))

    def visit_Call(self, node: ast.Call) -> ast.expr:
        if isinstance(node.func, ast.Name):  # a function, never a column of that name
            args = [self.visit(argument) for argument in node.args]
            return ast.Call(node.func, args, node.keywords)
        return cast("ast.expr", self.generic_visit(node))

    def visit_BinOp(self, node: ast.BinOp) -> ast.expr:
        if self._judge.family(node) == STRING:
            return self._bind(self._joined(node))
        whole = self._integers.calculated(node)
        return cast("ast.expr", self.generic_visit(node)) if whole is None else self._bind(whole)

    def _joined(self, node: ast.expr) -> Any:
        """The text of a join, because pandas' evaluator joins no literal. A missing part gives a
        missing result."""
        if isinstance(node, ast.BinOp):
            part = self._operand_text if joins_text(node) else self._joined
            return part(node.left) + part(node.right)
        if isinstance(node, ast.Constant):
            return node.value
        column = self._plain[self._parsed.column(cast("ast.Name", node).id)].astype(object)
        return column.where(column.notna(), None)

    def _operand_text(self, node: ast.expr) -> Any:
        """An operand of `concat` as text, refused by what it evaluates to before any `+`."""
        text = as_text(self._operand_value(node))
        if text is NOT_TEXT:
            name = next(iter(self._parsed.names(node)), "")
            self._refuse(WhenTypeMismatch(name, TypeProblem.NUMBER_IN_TEXT))
        return text

    def _operand_value(self, node: ast.expr) -> Any:
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name) or (isinstance(node, ast.BinOp) and joins_text(node)):
            return self._joined(node)
        part = self.visit(copy.deepcopy(node))
        read = self._reads(part)
        bare = isinstance(part, ast.Name) and part.id in read
        return read[part.id] if bare else self._evaluate(ast.unparse(part), read)

    def visit_BoolOp(self, node: ast.BoolOp) -> ast.expr:
        return ast.BoolOp(node.op, [self._truth(value) for value in node.values])

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.expr:
        whole = self._integers.calculated(node)
        if whole is not None:
            return self._bind(whole)
        negates = isinstance(node.op, ast.Not) or (
            isinstance(node.op, ast.Invert) and self._judge.family(node.operand) == BOOL
        )
        operand = self._truth(node.operand) if negates else self.visit(node.operand)
        return ast.UnaryOp(node.op, operand)

    def _truth(self, node: ast.expr) -> ast.expr:
        """A part that is read as true or false. A blank is not true."""
        return self._settled(self.visit(node), blank=False)

    def _reads(self, node: ast.expr) -> dict[str, Any]:
        """The bound columns that `node` reads."""
        return {n.id: self.bound[n.id] for n in ast.walk(node) if _is_bound(n, self.bound)}

    def _settled(self, node: ast.expr, *, blank: bool) -> ast.expr:
        """`node` with a plain answer for each row, `blank` where it gives none."""
        read = self._reads(node)
        if all(isinstance(getattr(v, "dtype", _PLAIN), np.dtype) for v in read.values()):
            return node
        value = self._evaluate(ast.unparse(node), read)
        if getattr(getattr(value, "dtype", None), "kind", "") != "b":
            return node  # no truth value: the evaluator answers for the whole expression
        return self._bind(value.to_numpy(dtype=bool, na_value=blank))

    def visit_Compare(self, node: ast.Compare) -> ast.expr:
        sides = itertools.pairwise([node.left, *node.comparators])
        tests = [self._test(a, op, b) for (a, b), op in zip(sides, node.ops, strict=True)]
        return tests[0] if len(tests) == 1 else ast.BoolOp(ast.And(), tests)

    def _test(self, left: ast.expr, op: ast.cmpop, right: ast.expr) -> ast.expr:
        if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(left, _LISTS):
            left, right = right, left
        if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(right, _LISTS):
            op = ast.In() if isinstance(op, ast.Eq) else ast.NotIn()  # what a list means there
        for column, other, first in ((left, right, False), (right, left, True)):
            leaf = self._leaf(column, op, other, literal_first=first)
            if leaf is not None:
                cells = self._plain[leaf.ref]
                mask = column_leaf(cells, self.families[leaf.ref], leaf)
            else:
                mask = self._calculated_leaf(column, op, other, literal_first=first)
            if mask is not None:
                return self._bind(mask)
        test = ast.Compare(self._operand(left), [op], [self._operand(right)])
        return self._settled(test, blank=isinstance(op, (ast.NotEq, ast.NotIn)))

    def _calculated_leaf(
        self, part: ast.expr, op: ast.cmpop, other: ast.expr, *, literal_first: bool
    ) -> Any:
        """The answer for a calculation or a call that gives whole numbers, and for membership of
        one that gives narrow floats, by the rules of a column that holds them. Else None."""
        values = () if isinstance(part, (ast.Name, *_LISTS)) else self._values(other) or ()
        numbers = bool(values) and all(map(is_number, values))
        leaf = _as_leaf("", values, op, other, literal_first=literal_first) if numbers else None
        result = None if leaf is None else self._evaluated(part)
        if leaf is None or result is None or np.ndim(result) == 0:  # one number for every row
            return None
        if result.dtype.kind in "iu":
            return column_leaf(result, NUMBER, leaf)
        narrow = isinstance(leaf, InList) and is_narrow_float(result)
        return narrow_float_leaf(result, leaf) if narrow else None

    def _values(self, node: ast.expr) -> tuple[Any, ...] | None:
        """`_literals`, with the result of each item that calculates (`1 + 1`)."""
        values = _literals(node)
        if values is None or not isinstance(node, _LISTS):
            return values
        return tuple(
            np.asarray(self._evaluate(ast.unparse(item), {})).item()
            if _is_arithmetic(item)
            else value
            for item, value in zip(node.elts, values, strict=True)
        )

    def _operand(self, node: ast.expr) -> ast.expr:
        if isinstance(node, ast.Name) and self._parsed.column(node.id) in self._plain:
            column = self._plain[self._parsed.column(node.id)]
            return self._bind(self._integers.widened(node.id, column))
        return cast("ast.expr", self.visit(node))

    def _leaf(
        self, column: ast.expr, op: ast.cmpop, other: ast.expr, *, literal_first: bool
    ) -> Compare | InList | None:
        """A column against literals that fit it, as the leaf a `when:` has for it."""
        if not isinstance(column, ast.Name):
            return None
        name = self._parsed.column(column.id)
        held, values = self.families.get(name), self._values(other)
        if name not in self._plain or not values:
            return None
        if any(value is _NO_VALUE or literal_problem(held, value) for value in values):
            return None
        return _as_leaf(name, values, op, other, literal_first=literal_first)


def _as_leaf(
    ref: str, values: tuple[Any, ...], op: ast.cmpop, other: ast.expr, *, literal_first: bool
) -> Compare | InList | None:
    if isinstance(op, (ast.In, ast.NotIn)):
        return None if literal_first else InList(ref, values, negated=isinstance(op, ast.NotIn))
    if isinstance(other, _LISTS):
        return None
    return Compare(ref, _SIGNS[type(op)], values[0], literal_first=literal_first)


_SIGNS: dict[type[ast.cmpop], str] = {
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
}


_PLAIN = np.dtype(object)


def _is_bound(node: ast.AST, bound: Mapping[str, Any]) -> TypeGuard[ast.Name]:
    return isinstance(node, ast.Name) and node.id in bound


def _bare_names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _columns_read(parsed: ParsedExpression, frame: Any) -> list[str]:
    named = parsed.names()
    return [name for name in frame.columns if name in named and frame[name].ndim == 1]


def first_column_read(text: str, frame: Any) -> str | None:
    """A column that `text` reads, to name in an error."""
    parsed = parse_expression(text)
    return None if parsed is None else next(iter(_columns_read(parsed, frame)), None)


__all__ = [
    "EVALUATOR_NAMES",
    "ExpressionBinder",
    "Families",
    "ParsedExpression",
    "columns_read",
    "copied_column",
    "expression_family",
    "expression_type_mismatch",
    "families_after",
    "first_column_read",
    "parse_expression",
]
