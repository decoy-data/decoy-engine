"""The type rule of the `when:` predicate, for the free expressions of `filter` and `derive`.

Pandas evaluates these expressions, and its grammar is that of a Python expression with `&` and `|`
as `and` and `or` and with column names in backticks. So Python's own parser reads them here, and
only for judging: nothing is run. The rule judges a column against a literal, and arithmetic between
text and anything that is not text. Column against column, attributes and what no fact types are
left to the evaluator.
"""

from __future__ import annotations

import ast
import io
import itertools
import tokenize
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from decoy_engine.contracts.value_kind import BOOL, DATE, NUMBER, STRING
from decoy_engine.expressions._when_types import WhenTypeMismatch, WhenTypeProblem, literal_problem

FamilyOf = Callable[[str], "str | None"]

_WORDS = {"&": "and", "|": "or"}


@dataclass(frozen=True)
class ParsedExpression:
    """An expression as Python reads it. `columns` maps a stand-in to the name in backticks."""

    body: ast.expr
    columns: Mapping[str, str] = field(default_factory=dict)

    def column(self, name: str) -> str:
        return self.columns.get(name, name)


def _without_backticks(text: str) -> tuple[str, dict[str, str]]:
    """`text` with a stand-in for each name in backticks, and the names by stand-in. A backtick
    inside a string literal stays."""
    columns: dict[str, str] = {}
    out: list[str] = []
    quote, escaped, at = "", False, 0
    while at < len(text):
        char = text[at]
        end = text.find("`", at + 1) if char == "`" and not quote else -1
        if end > at + 1:
            name = f"_q{len(columns)}"
            columns[name] = text[at + 1 : end]
            out.append(name)
            at = end + 1
            continue
        if quote:
            quote = "" if char == quote and not escaped else quote
            escaped = char == "\\" and not escaped
        elif char in ("'", '"'):
            quote = char
        out.append(char)
        at += 1
    return "".join(out), columns


def parse_expression(text: str) -> ParsedExpression | None:
    """`text` parsed, or None when Python cannot read it: the evaluator refuses it then."""
    plain, columns = _without_backticks(text.strip())
    try:
        source = io.StringIO(plain)
        tokens = [
            (tokenize.NAME, _WORDS[token.string])
            if token.type == tokenize.OP and token.string in _WORDS
            else (token.type, token.string)
            for token in tokenize.generate_tokens(source.readline)
        ]
        body = ast.parse(tokenize.untokenize(tokens).strip(), mode="eval").body
    except (SyntaxError, ValueError, tokenize.TokenError, RecursionError, MemoryError):
        return None
    return ParsedExpression(body, columns)


def _literals(node: ast.expr) -> tuple[Any, ...] | None:
    """The values of a literal or a list of literals, else None."""
    try:
        value = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None
    values = tuple(value) if isinstance(value, (list, tuple, set)) else (value,)
    return values if all(isinstance(v, (str, int, float)) for v in values) else None


class _Judge:
    """One walk over an expression: the family of each part, and the first problem met."""

    def __init__(
        self, parsed: ParsedExpression, family_of: FamilyOf, *, comparisons: bool = True
    ) -> None:
        self._parsed = parsed
        self._comparisons = comparisons
        self._family_of = family_of
        self.found: WhenTypeMismatch | None = None

    def _report(self, node: ast.expr, problem: WhenTypeProblem) -> None:
        names = [n.id for n in ast.walk(node) if isinstance(n, ast.Name)]
        if self.found is None and names:
            self.found = WhenTypeMismatch(self._parsed.column(names[0]), problem)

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
        return None

    def _unary(self, node: ast.UnaryOp) -> str | None:
        held = self.family(node.operand)
        if isinstance(node.op, ast.Not):
            return BOOL
        if held == STRING:
            self._report(node.operand, WhenTypeProblem.TEXT_IN_ARITHMETIC)
        return held if held in (NUMBER, BOOL) else None

    def _function(self, node: ast.Call) -> str | None:
        """The functions pandas has are those of numbers."""
        held = [self.family(argument) for argument in node.args]
        for argument, one in zip(node.args, held, strict=True):
            if one == STRING:
                self._report(argument, WhenTypeProblem.TEXT_IN_ARITHMETIC)
        return NUMBER if held and all(one == NUMBER for one in held) else None

    def _arithmetic(self, node: ast.BinOp) -> str | None:
        left, right = self.family(node.left), self.family(node.right)
        joins = isinstance(node.op, ast.Add)
        if joins and left == right == STRING:
            return STRING
        for text, held, other, across in (
            (node.left, left, node.right, right),
            (node.right, right, node.left, left),
        ):
            if held != STRING or (joins and across is None):
                continue
            if any(isinstance(n, ast.Name) for n in ast.walk(text)):
                self._report(text, WhenTypeProblem.TEXT_IN_ARITHMETIC)
            elif across == NUMBER:
                self._report(other, WhenTypeProblem.NUMBER_WITH_TEXT)
        return NUMBER if left == right == NUMBER else None

    def _comparison(self, node: ast.Compare) -> str:
        sides = [node.left, *node.comparators]
        for side in sides:
            self.family(side)
        for left, right in itertools.pairwise(sides):
            for column, other in ((left, right), (right, left)):
                values = _literals(other)
                if self._comparisons and isinstance(column, ast.Name) and values is not None:
                    self._judge_literals(column, values)
        return BOOL

    def _judge_literals(self, column: ast.Name, values: tuple[Any, ...]) -> None:
        held = self._family_of(self._parsed.column(column.id))
        for value in values:
            problem = literal_problem(held, value)
            if held == DATE:  # pandas compares a date column with no literal
                problem = WhenTypeProblem.DATE_NOT_COMPARED
            if problem is not None:
                self._report(column, problem)


def _constant_family(value: object) -> str | None:
    if isinstance(value, bool):
        return BOOL
    if isinstance(value, (int, float)):
        return NUMBER
    return STRING if isinstance(value, str) else None


def expression_type_mismatch(
    parsed: ParsedExpression, family_of: FamilyOf, *, comparisons: bool
) -> WhenTypeMismatch | None:
    """The first place where the expression meets two types, or None. `comparisons` judges a column
    against a literal too, and not only arithmetic."""
    judge = _Judge(parsed, family_of, comparisons=comparisons)
    judge.family(parsed.body)
    return judge.found


def expression_family(parsed: ParsedExpression, family_of: FamilyOf) -> str | None:
    """What the result of the expression holds, or None when it is not known."""
    return _Judge(parsed, family_of).family(parsed.body)


def join_text(parsed: ParsedExpression, family_of: FamilyOf, frame: Any) -> tuple[Any, Any] | None:
    """The parts of the expression that join text, made here, because pandas' evaluator cannot.

    None when it joins none. Else `(result, frame)`: the result itself when the whole expression is
    one join, or the text of the rest of the expression with the frame it reads. A missing part
    gives a missing result, as every other operation does."""
    joined: dict[str, Any] = {}

    def made(node: ast.expr) -> Any:
        if isinstance(node, ast.Name):
            return frame[parsed.column(node.id)]
        if isinstance(node, ast.Constant):
            return node.value
        assert isinstance(node, ast.BinOp)  # noqa: S101 -- `family` gave text for nothing else
        return made(node.left) + made(node.right)

    class Lift(ast.NodeTransformer):
        def visit_BinOp(self, node: ast.BinOp) -> ast.expr:
            if _Judge(parsed, family_of).family(node) != STRING:
                self.generic_visit(node)
                return node
            name = f"_t{len(joined)}"
            joined[name] = made(node)
            return ast.Name(name, ast.Load())

    body = Lift().visit(ast.parse(ast.unparse(parsed.body), mode="eval").body)
    if not joined:
        return None
    if isinstance(body, ast.Name) and body.id in joined:
        return joined[body.id], frame
    named = {stand_in: frame[column] for stand_in, column in parsed.columns.items()}
    return ast.unparse(body), frame.assign(**named, **joined)


__all__ = [
    "ParsedExpression",
    "expression_family",
    "expression_type_mismatch",
    "join_text",
    "parse_expression",
]
