"""One closed text and one boundary for public refusals that must carry no data value.

Two parts, both registry-tier (no pandas, pyarrow, fileaccess or safe_output import):

* `CodedRefusal` is the base of the four coded public refusal families (carrier, transform, DP fit
  and DP budget). Its text is a pure function of ``(family, code, column, problem)``: the registry
  summary of the code, the fixed text of the `TypeProblem` or else the fixed hint the family
  declares for that code, and a configured column name that passed `approve_name`. It accepts no
  free text, so a raise site cannot put a submitted value into the exception, and a rebuilt copy
  (pickle, boundary) has the same text.
* `refusal_boundary` wraps a public entry. A failure the engine did not raise itself (a pandas,
  numpy or OpenDP error) never leaves: it is replaced by the entry's fixed fallback, raised with no
  chain. An engine `CodedRefusal` is rebuilt from its checked fields, so notes, stale args and an
  attached chain are dropped. Pattern: OWASP Error Handling (a generic coded error at the trust
  boundary, detail kept out of the response), as SQLAlchemy `hide_parameters` and Pydantic
  `hide_input_in_errors` move the guarantee from each call site to the library.
"""

from __future__ import annotations

import functools
import inspect
import logging
import sys
from collections.abc import Callable, Mapping
from enum import Enum
from types import MappingProxyType
from typing import Any, TypeVar, cast

from decoy_engine._error_base import DecoyError, raise_bare
from decoy_engine._opaque import OpaqueBox
from decoy_engine._safe_text import SafeText, fresh_resource_failure
from decoy_engine._safe_text._name import approve_name
from decoy_engine.reasons import decoy as _decoy
from decoy_engine.reasons._registry import catalog_summary
from decoy_engine.reasons._types import ReasonCode

__all__ = ["CodedRefusal", "TypeProblem", "refusal_boundary", "type_problem_text"]

_F = TypeVar("_F", bound=Callable[..., Any])
_log = logging.getLogger(__name__)

# A family body may hold only its hint table, its docstring and interpreter metadata. Anything
# else (a constructor, a renderer, a reducer, an attribute hook) could rebuild the text from a
# value, so the class is refused at definition.
_FAMILY_BODY = frozenset(
    {
        "HINTS",
        "__module__",
        "__qualname__",
        "__doc__",
        "__annotations__",
        "__annotate__",
        "__annotate_func__",
        "__annotations_cache__",
        "__firstlineno__",
        "__static_attributes__",
        "__classdictcell__",
        "__orig_bases__",
    }
)

# Tests set this to refuse an unregistered code; production stores the registered fallback symbol.
STRICT = False


def _resolve(code: object, column: object) -> tuple[ReasonCode, str | None]:
    """The registered code and the approved column, or the registered fallback symbol.

    ``ReasonCode`` is a ``str`` subclass anyone can build with any string, so the catalog is
    asked, by exact type and by the frozen snapshot. A miss drops the untrusted namespace, code
    and column: strict mode (tests) refuses it, production stores the registered symbol.
    """
    if (
        type(code) is ReasonCode
        and type(code.namespace) is str
        and catalog_summary(code.namespace, str.__str__(code)) is not None
    ):
        if code == _decoy.UNREGISTERED_REASON and code.namespace == "decoy":
            return _decoy.UNREGISTERED_REASON, None
        approved = approve_name(column) if type(column) is str else None
        return code, approved
    if STRICT:
        raise TypeError("a refusal needs a registered reason code")
    return _decoy.UNREGISTERED_REASON, None


class TypeProblem(str, Enum):
    """Experimental: what two types an expression meets, and so which edit repairs it. The list is
    closed; a kind holds no part of the config."""

    TEXT_WITH_NUMBER = "text_with_number"
    TEXT_WITH_BOOLEAN = "text_with_boolean"
    NUMBER_WITH_TEXT = "number_with_text"
    BOOLEAN_WITH_TEXT = "boolean_with_text"
    NOT_A_DATE = "not_a_date"
    NOT_A_TIMESTAMP = "not_a_timestamp"
    OFFSET_NOT_WANTED = "offset_not_wanted"
    OFFSET_MISSING = "offset_missing"
    NO_LITERAL = "no_literal"
    # Only in the free expressions of a transform.
    TEXT_IN_ARITHMETIC = "text_in_arithmetic"
    LONG_EXPONENT = "long_exponent"
    NUMBER_IN_TEXT = "number_in_text"
    TWO_COLUMNS = "two_columns"
    NO_VALUE = "no_value"
    GENERATE_ONLY_FUNCTION = "generate_only_function"

    @classmethod
    def token(cls, value: object) -> str | None:
        """The plain string of `value` when it is one of the kinds, else None: what an error may
        store."""
        known = type(value) in (cls, str) and value in tuple(cls)
        return cls(value).value if known else None


_PROBLEM_TEXTS = {
    TypeProblem.TEXT_WITH_NUMBER: SafeText.const(
        "The expression compares a text column with a number. Write the value in quotes, as the "
        "column holds it, or declare the column as a number, for example with logical_type: integer "
        "and parse_format: {id: integer/ascii/v1}."
    ),
    TypeProblem.TEXT_WITH_BOOLEAN: SafeText.const(
        "The expression compares a text column with True or False. Write the word in quotes, "
        "as the column holds it."
    ),
    TypeProblem.NUMBER_WITH_TEXT: SafeText.const(
        "The expression uses quoted text with a number column. Write a number without quotes and "
        "without leading zeros, for example 25. To find a word such as n/a in a number column that "
        "is declared on text, compare a second source column with the same values, declared with "
        "logical_type: string and parse_format: {id: string/exact/v1}, and list the word on the "
        "number column in sentinel_to_null: {id: sentinel/exact/v1, values: [n/a]}."
    ),
    TypeProblem.BOOLEAN_WITH_TEXT: SafeText.const(
        "The expression compares a true/false column with quoted text. Write True or False "
        "without quotes."
    ),
    TypeProblem.NOT_A_DATE: SafeText.const(
        "The expression compares a date column with something that is not a date. Write the "
        "day in quotes as YYYY-MM-DD."
    ),
    TypeProblem.NOT_A_TIMESTAMP: SafeText.const(
        "The expression compares a timestamp column with something that is not a date or time. "
        "Write it in quotes as YYYY-MM-DD HH:MM:SS. When the column has a time zone, add the "
        "offset, as in YYYY-MM-DD HH:MM:SS+00:00."
    ),
    TypeProblem.OFFSET_NOT_WANTED: SafeText.const(
        "The expression compares a timestamp column that has no time zone with a time that has "
        "an offset. Remove the offset."
    ),
    TypeProblem.OFFSET_MISSING: SafeText.const(
        "The expression compares a timestamp column that has a time zone with a time that has "
        "no offset. Add the offset, as in YYYY-MM-DD HH:MM:SS+00:00."
    ),
    TypeProblem.NO_LITERAL: SafeText.const(
        "The expression reads a time or binary column, which no literal can match. Use "
        "another column."
    ),
    TypeProblem.TEXT_IN_ARITHMETIC: SafeText.const(
        "The transform calculates with a text column. Text can only be joined to text with +. To "
        "calculate, declare the column as a number, for example with logical_type: integer and "
        "parse_format: {id: integer/ascii/v1}."
    ),
    TypeProblem.NUMBER_IN_TEXT: SafeText.const(
        "The transform joins text to a number, and text joins to text only. To join a number "
        "column, add a source column that holds the same values stored as text, and join that one. "
        "In a CSV file, declare it with logical_type: string and parse_format: {id: "
        "string/exact/v1}. A calculated number cannot be joined to text."
    ),
    TypeProblem.TWO_COLUMNS: SafeText.const(
        "The transform compares a text column with a column of another type. If the values allow "
        "it, declare the text column as that type, for a number with logical_type: integer and "
        "parse_format: {id: integer/ascii/v1}, and leave the other column as it is. A column "
        "cannot be declared true/false: compare with a second source column that holds the same "
        "values stored as text."
    ),
    TypeProblem.NO_VALUE: SafeText.const(
        "The transform compares a column with something that is no text, number, True or False, "
        "such as None. Leave it out of a list. Elsewhere compare with a plain value; a column "
        "compared with itself, as in name != name, finds the rows without a value."
    ),
    TypeProblem.GENERATE_ONLY_FUNCTION: SafeText.const(
        "The transform calls a function that filter and derive do not have. Remove the call. To put texts together, join text with +, as in first + ' ' + last. To "
        "keep part of a text, give the column the truncate strategy. To change only some rows, "
        "give the column's rule a when: condition."
    ),
    TypeProblem.LONG_EXPONENT: SafeText.const(
        "The transform holds a number whose exponent is written with ten digits or more. Write the "
        "number with a shorter exponent, or without one."
    ),
}


def type_problem_text(problem: str) -> SafeText:
    """Experimental: what is wrong and what to write, for the `problem` of an error. The text is
    fixed."""
    token = TypeProblem.token(problem)
    if token is None:
        raise TypeError("type_problem_text takes a TypeProblem")
    return cast(SafeText, _PROBLEM_TEXTS[TypeProblem(token)])


class CodedRefusal(DecoyError):  # noqa: N818
    """A refusal whose whole text is fixed by its code. Use a concrete family, not this base."""

    HINTS: Mapping[str, str] = MappingProxyType({})
    code: ReasonCode
    column: str | None
    message: str
    problem: str | None = None

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for base in cls.__bases__:
            if base is not CodedRefusal and issubclass(base, CodedRefusal):
                raise TypeError("a concrete refusal family cannot be subclassed")
        body = vars(cls)
        extra = set(body) - _FAMILY_BODY
        if extra:
            raise TypeError("a refusal family may declare only HINTS")
        hints = body.get("HINTS", {})
        if not isinstance(hints, Mapping) or not all(
            type(k) is str and type(v) is str for k, v in hints.items()
        ):
            raise TypeError("HINTS must map code strings to fixed phrases")
        cls.HINTS = MappingProxyType(dict(hints))

    def __init__(
        self, code: ReasonCode, /, *, column: str | None = None, problem: str | None = None
    ) -> None:
        if type(self) is CodedRefusal:
            raise TypeError("CodedRefusal is a base; raise a concrete family")
        resolved, approved = _resolve(code, column)
        summary = catalog_summary(resolved.namespace, str.__str__(resolved)) or ""
        kind = TypeProblem.token(problem)
        hint = type(self).HINTS.get(str.__str__(resolved), "")
        if kind is not None:
            self.problem = kind
            hint = str(type_problem_text(kind))
        where = "" if approved is None else f"column {approved!r}: "
        message = f"[{str.__str__(resolved)}] {where}{summary}"
        if hint:
            message = f"{message} {hint}"
        self.code = resolved
        self.column = approved
        self.message = message
        super().__init__(message)

    def __reduce__(self) -> tuple[Any, ...]:
        # No instance dict: the text is rebuilt from the code, so a pickle cannot carry another.
        held = (str.__str__(self.code), self.code.namespace, self.column, self.problem)
        return (_rebuild, (type(self), *held))


def _rebuild(
    cls: type[CodedRefusal],
    code: str,
    namespace: str,
    column: str | None,
    problem: str | None = None,
) -> CodedRefusal:
    return cls(ReasonCode(code, namespace), column=column, problem=problem)


Resource = Callable[[BaseException], BaseException | None]


def _checked_copy(exc: CodedRefusal) -> BaseException | None:
    """A fresh refusal of the same family built from the stored code, column and kind only."""
    fields = object.__getattribute__(exc, "__dict__")
    code = fields.get("code")
    if type(code) is not ReasonCode:
        return None
    return type(exc)(code, column=fields.get("column"), problem=fields.get("problem"))


def _outgoing(
    exc: Exception,
    fallback: Callable[[], BaseException],
    entry: str,
    resource: Resource | None,
    inherited_id: int | None,
) -> BaseException:
    if isinstance(exc, CodedRefusal):
        rebuilt = _checked_copy(exc)
        if rebuilt is not None:
            return rebuilt
    elif isinstance(exc, DecoyError):
        return exc  # an engine domain refusal from its own checked producer
    else:
        fresh = resource(exc) if resource is not None else None
        if fresh is None:
            fresh = fresh_resource_failure(exc, inherited_id=inherited_id)
        if fresh is not None:
            return fresh
    _log.debug("refusal boundary replaced a foreign failure (entry=%s)", entry)
    return fallback()


def refusal_boundary(
    fallback: Callable[[], BaseException], *, entry: str, resource: Resource | None = None
) -> Callable[[_F], _F]:
    """Decorate a synchronous public entry so no foreign exception text leaves it.

    ``fallback`` builds the entry's fixed refusal and is called only on a failure. ``resource``
    is an optional domain hook (for example an Arrow capacity limit) tried first; then the shared
    memory and storage rule (`decoy_engine._safe_text`) runs on every boundary, so an inner boundary
    can never turn a resource failure into its domain refusal. Both return a fresh value-free
    exception or ``None``. The rule ignores the exception the caller was already handling when
    the boundary was entered (Python links it as the `__context__` of whatever the operation
    raises). ``entry`` is the fixed name the one DEBUG record carries. Arguments travel in an `OpaqueBox` so the wrapper frame holds no
    value; the result is returned unchanged and nothing is logged on success.
    """

    def decorate(fn: _F) -> _F:
        if (
            inspect.isgeneratorfunction(fn)
            or inspect.isasyncgenfunction(fn)
            or inspect.iscoroutinefunction(fn)
        ):
            raise TypeError(
                f"{fn.__qualname__} must be a plain function to take a refusal boundary"
            )

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            box = OpaqueBox(args, kwargs)
            del args, kwargs
            # Only the id: a reference would keep the caller's exception, and its text, alive in
            # this frame.
            inherited = sys.exc_info()[1]
            inherited_id = None if inherited is None else id(inherited)
            del inherited
            try:
                return fn(*box.item(0), **box.item(1))
            except Exception as exc:
                outgoing = _outgoing(exc, fallback, entry, resource, inherited_id)
            raise raise_bare(outgoing)

        wrapper.__decoy_refusal_boundary__ = True  # type: ignore[attr-defined]
        return wrapper  # type: ignore[return-value]

    return decorate
