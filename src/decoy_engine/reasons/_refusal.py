"""One closed text and one boundary for public refusals that must carry no data value.

Two parts, both registry-tier (no pandas, pyarrow, fileaccess or safe_output import):

* `CodedRefusal` is the base of the four coded public refusal families (carrier, transform, DP fit
  and DP budget). Its text is a pure function of ``(family, code, column)``: the registry
  summary of the code, the fixed hint the family declares for that code, and a configured column
  name that passed `approve_name`. It accepts no free text, so a raise site cannot put a submitted
  value into the exception, and a rebuilt copy (pickle, boundary) has the same text.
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
from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Any, TypeVar

from decoy_engine._error_base import DecoyError, raise_bare
from decoy_engine._opaque import OpaqueBox
from decoy_engine._safe_text._name import approve_name
from decoy_engine.reasons import decoy as _decoy
from decoy_engine.reasons._registry import catalog_summary
from decoy_engine.reasons._types import ReasonCode

__all__ = ["CodedRefusal", "refusal_boundary", "register_resource_classifier"]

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


class CodedRefusal(DecoyError):  # noqa: N818
    """A refusal whose whole text is fixed by its code. Use a concrete family, not this base."""

    HINTS: Mapping[str, str] = MappingProxyType({})
    code: ReasonCode
    column: str | None
    message: str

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

    def __init__(self, code: ReasonCode, /, *, column: str | None = None) -> None:
        if type(self) is CodedRefusal:
            raise TypeError("CodedRefusal is a base; raise a concrete family")
        resolved, approved = _resolve(code, column)
        summary = catalog_summary(resolved.namespace, str.__str__(resolved)) or ""
        hint = type(self).HINTS.get(str.__str__(resolved), "")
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
        return (_rebuild, (type(self), str.__str__(self.code), self.code.namespace, self.column))


def _rebuild(
    cls: type[CodedRefusal], code: str, namespace: str, column: str | None
) -> CodedRefusal:
    return cls(ReasonCode(code, namespace), column=column)


Resource = Callable[[BaseException], BaseException | None]

# The one memory and storage rule every boundary applies before its domain fallback. The
# classifier lives in `fileaccess` (above this layer), which registers it once when the package
# imports; the engine root imports `fileaccess`, so every boundary sees it.
_shared_resource: Resource | None = None


def register_resource_classifier(classifier: Resource) -> None:
    """Install the shared resource rule. One classifier per process; a second, different one is a
    wiring error."""
    global _shared_resource
    if _shared_resource is not None and _shared_resource is not classifier:
        raise TypeError("a resource classifier is already registered")
    _shared_resource = classifier


def _checked_copy(exc: CodedRefusal) -> BaseException | None:
    """A fresh refusal of the same family built from the stored code and column only."""
    fields = object.__getattribute__(exc, "__dict__")
    code = fields.get("code")
    if type(code) is not ReasonCode:
        return None
    return type(exc)(code, column=fields.get("column"))


def _outgoing(
    exc: Exception,
    fallback: Callable[[], BaseException],
    entry: str,
    resource: Resource | None,
) -> BaseException:
    if isinstance(exc, CodedRefusal):
        rebuilt = _checked_copy(exc)
        if rebuilt is not None:
            return rebuilt
    elif isinstance(exc, DecoyError):
        return exc  # an engine domain refusal from its own checked producer
    else:
        for rule in (resource, _shared_resource):
            fresh = rule(exc) if rule is not None else None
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
    memory and storage rule registered by `fileaccess` runs on every boundary, so an inner boundary
    can never turn a resource failure into its domain refusal. Both return a fresh value-free
    exception or ``None``. ``entry`` is the fixed name the
    one DEBUG record carries. Arguments travel in an `OpaqueBox` so the wrapper frame holds no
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
            try:
                return fn(*box.item(0), **box.item(1))
            except Exception as exc:
                outgoing = _outgoing(exc, fallback, entry, resource)
            raise raise_bare(outgoing)

        wrapper.__decoy_refusal_boundary__ = True  # type: ignore[attr-defined]
        return wrapper  # type: ignore[return-value]

    return decorate
