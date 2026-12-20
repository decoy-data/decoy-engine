"""`ExecutionError` and the lazy-source refusal, as a leaf.

`decoy_engine.execution._errors` re-exports both and stays the home every caller imports. The
class lives here so a lower layer (the lazy CSV source in `profile/`) can raise the refusal
without importing the execution package, which would load every execution module and cycle on
any future execution export that names a profile type.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final, NoReturn, cast

from decoy_engine import reasons
from decoy_engine._capacity.adapter_tables import coded_namespace
from decoy_engine._error_base import DecoyError, safe_text_of
from decoy_engine._safe_text import SafeText
from decoy_engine._safe_text._name import approve_name
from decoy_engine.reason_adapter import captured_record, restore_capture
from decoy_engine.reasons import ReasonCode, safe_reason_summary

# What stands in the text for a table or column name that fails `approve_name`.
UNSAFE_NAME_TEXT: Final = "<name>"


def name_text(value: object) -> str:
    """A table or column name as plain text: the name when it passes `approve_name`, else the
    fixed `<name>`. The one rule that turns a name into execution error text; a name is physical
    data (a file header, a source-map key) and can carry a credential or a locator."""
    approved = approve_name(value)
    return UNSAFE_NAME_TEXT if approved is None else approved


def name_repr(value: object) -> str:
    """`name_text`, quoted as `repr` quotes a name. The placeholder stays unquoted."""
    approved = approve_name(value)
    return UNSAFE_NAME_TEXT if approved is None else repr(approved)


def names_text(values: Any) -> str:
    """A list, tuple or set of names as `repr` shows it, each name through `name_text`. Any other
    value is a single name."""
    if isinstance(values, (list, tuple, set, frozenset)):
        return repr(type(values)(name_text(v) for v in values))
    return name_repr(values)


# A linked job's capacity refusals are built by `fk_capacity_refusal` alone. It passes this seal;
# any other construction with one of these codes is refused, whatever name the code arrives under,
# so no second builder can drift from the factory's value-free text.
_CAPACITY_SEAL: Final = object()
_FACTORY_ONLY_CODES: Final = frozenset(
    {
        reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED,
        reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED,
        reasons.runtime.FK_SEQUENTIAL_CAPACITY_EXCEEDED,
    }
)

# The one checked text path of the coded families (`ExecutionError`, `PlanCompileError`). The
# public text is the catalog summary of the resolved code, or a `SafeText` literal the raise site
# passes as `text=`. A `message=` or positional string is dropped at construction, so built text
# (a name, a value, a forwarded fragment) has no way in. Pattern: OWASP Error Handling (a generic
# coded error at the trust boundary), as `reasons.CodedRefusal` does for the four DP families.
# Free functions, so mutation testing reaches them (mutmut skips decorated-class bodies).
_TEXT_FALLBACK: Final = cast(SafeText, SafeText.const("Operation failed."))
_CODE_TYPES: Final = (str, ReasonCode)
# A family subclass may not define these: each could print or copy text the core did not check.
_GUARDED_NAMES: Final = frozenset({"__str__", "__repr__", "__reduce__", "__reduce_ex__", "args"})


def resolve_code(family: type, code: object) -> ReasonCode:
    """The registered identity of ``code`` for an error of class ``family``.

    An exact ``ReasonCode`` registered in its own namespace is kept, whatever family raises it. A
    plain string (or a symbol that misses its own namespace) is looked up in the family's namespace
    from the adapter's coded table, the same map and precedence `reason_adapter` reads. A miss gives
    the registered fallback `decoy.unregistered_reason`; the supplied token is not kept."""
    if (
        type(code) is ReasonCode
        and type(code.namespace) is str
        and reasons.find(code.namespace, str.__str__(code)) is not None
    ):
        return code
    if type(code) in _CODE_TYPES:
        wire = str.__str__(cast(str, code))
        namespace = coded_namespace(family)
        if namespace is not None and reasons.find(namespace, wire) is not None:
            return ReasonCode(wire, namespace)
    return reasons.decoy.UNREGISTERED_REASON


def refusal_text(code: ReasonCode, text: object) -> SafeText:
    """``text`` when it is an exact ``SafeText``, else the catalog summary of ``code``."""
    if type(text) is SafeText:
        return text
    summary = safe_reason_summary(code.namespace, str.__str__(code))
    return summary if summary is not None else _TEXT_FALLBACK


def refuse_overrides(cls: type) -> None:
    """Refuse a family subclass that defines a text or copy hook of its own."""
    if _GUARDED_NAMES & set(vars(cls)):
        raise TypeError(f"{cls.__qualname__} may not override the checked text or reducer")


def install_text(exc: DecoyError, code: ReasonCode, text: object) -> None:
    """Store the one text for the resolved ``code``, which `safe_text_of`, ``args[0]`` and
    ``.message`` (`checked_message`) all read. The caller stores ``code`` itself."""
    checked = refusal_text(code, text)
    exc._literal = checked if type(text) is SafeText else None  # type: ignore[attr-defined]
    DecoyError.__init__(exc, checked)


def checked_message(error: DecoyError) -> str:
    """``.message`` of a coded family: the stored checked text, so it cannot drift from ``args``."""
    text = safe_text_of(error)
    return "" if text is None else str(text)


def _field_names(cls: type) -> tuple[str, ...]:
    names: list[str] = []
    for klass in reversed(cls.__mro__):
        for name in vars(klass).get("_FIELDS", ()):
            if name not in names:
                names.append(name)
    return tuple(names)


def refusal_reduce(exc: DecoyError) -> tuple[Any, ...]:
    """The one family reducer: the class, the code identity, the checked fields, the literal, the
    capacity seal and the tagged reason record. No ``args`` replay, no subclass constructor."""
    held = object.__getattribute__(exc, "__dict__")
    code = held.get("code")
    code = code if type(code) is ReasonCode else reasons.decoy.UNREGISTERED_REASON
    fields = {name: held.get(name) for name in _field_names(type(exc))}
    literal = held.get("_literal")
    state = (
        str.__str__(code),
        code.namespace,
        fields,
        literal if type(literal) is SafeText else None,
        held.get("_sealed") is True,
        captured_record(exc),
    )
    return (rebuild_refusal, (type(exc), *state))


def rebuild_refusal(
    cls: type[DecoyError],
    wire: str,
    namespace: str,
    fields: dict[str, Any],
    literal: SafeText | None,
    sealed: bool,
    record: object,
) -> DecoyError:
    """A copy from the reduced state alone: the code is resolved again and the text is rebuilt."""
    exc = cls.__new__(cls)
    exc.code = resolve_code(cls, ReasonCode(wire, namespace))  # type: ignore[attr-defined]
    install_text(exc, exc.code, literal)  # type: ignore[attr-defined]
    for name in _field_names(cls):
        setattr(exc, name, fields.get(name))
    exc._sealed = sealed is True  # type: ignore[attr-defined]
    restore_capture(exc, record)
    return exc


def approved_path(path: object) -> str | None:
    """A dotted config location when every segment passes `approve_name`, else None."""
    if type(path) is not str:
        return None
    return path if all(approve_name(part) is not None for part in path.split(".")) else None


class ExecutionError(DecoyError):
    """Execution-boundary / runner failure. Carries a machine-readable code.

    The text is the catalog summary of the resolved code, or the exact ``SafeText`` passed as
    ``text`` (any other ``text`` is ignored, so ``text`` is typed ``object`` and the public
    signature does not name the private ``SafeText``). ``message`` is accepted for old call sites
    and dropped. ``.column`` is stored only when it passes `approve_name`."""

    _FIELDS: tuple[str, ...] = ("column",)
    message = property(checked_message)

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        refuse_overrides(cls)

    def __init__(
        self,
        *,
        code: str,
        message: str = "",
        column: str | None = None,
        text: object = None,
        _seal: object = None,
    ) -> None:
        del message  # dropped: free text never reaches the public text
        resolved = resolve_code(type(self), code)
        sealed = _seal is _CAPACITY_SEAL
        factory_only = (type(code) in _CODE_TYPES and code in _FACTORY_ONLY_CODES) or (
            resolved in _FACTORY_ONLY_CODES
        )
        if factory_only and not sealed:
            raise TypeError("capacity refusals are built by fk_capacity_refusal")
        self._sealed = sealed
        # Set by the source-read callbacks: the column a value-free error names. A name that
        # fails `approve_name` is dropped here, so no caller can store an unsafe one.
        self.column = approve_name(column) if column is not None else None
        self.code = resolved
        install_text(self, resolved, text)

    def __reduce__(self) -> tuple[Any, ...]:
        return refusal_reduce(self)


# Pickles, tracebacks and `__module__` consumers keep seeing the execution home, not this leaf.
ExecutionError.__module__ = "decoy_engine.execution._errors"


def lazy_source_changed(table: str, detail: str) -> ExecutionError:
    """The one constructor of the `lazy_source_changed` refusal, for every lazy source backend."""
    return ExecutionError(
        code=reasons.runtime.LAZY_SOURCE_CHANGED,
        message=(
            f"the source of table {name_repr(table)} changed between routing and the read: "
            f"{detail}."
        ),
    )


def source_location_text(table: str | None, column: str | None) -> str:
    """The table and column phrase every source-date and source-read refusal names. Each name
    passes `approve_name` first; one that fails is dropped from the phrase."""
    table, column = approve_name(table), approve_name(column)
    if column is None:
        return f"a column of table {table!r}" if table is not None else "a column"
    return f"table {table!r} column {column!r}" if table is not None else f"column {column!r}"


def _unrepresentable_refusal(
    code: str, column: str | None, table: str | None, note: str = ""
) -> ExecutionError:
    """The one builder of the conversion refusals. The table and the column are physical names:
    `source_location_text` and `ExecutionError.column` both apply `approve_name`, so a name that
    fails (a credential, a URL, a long or odd string) is dropped from the text and the field."""
    text = f"{source_location_text(table, column)} holds a value pandas cannot represent.{note}"
    return ExecutionError(code=code, message=text, column=column if type(column) is str else None)


# The `on_unrepresentable` callbacks of the source-read boundary (`arrow_to_frame`). Each names the
# table (when known) and the column, never a value, and raises `from None` so no pandas or Arrow
# text rides along. `column` is what the chunked diagnosis matches on.
def source_column_unrepresentable(table: str | None = None) -> Callable[[str | None], NoReturn]:
    """The callback for a read with no stricter code of its own (profile, fidelity, kernels)."""

    def raise_coded(column: str | None) -> NoReturn:
        raise _unrepresentable_refusal(
            reasons.runtime.SOURCE_COLUMN_UNREPRESENTABLE, column, table
        ) from None

    return raise_coded


def full_frame_unrepresentable(table: str | None, note: str) -> Callable[[str | None], NoReturn]:
    """The callback of the pandas execution routes, which convert every source column."""

    def raise_coded(column: str | None) -> NoReturn:
        raise _unrepresentable_refusal(
            reasons.runtime.FULL_FRAME_VALUE_UNREPRESENTABLE, column, table, note
        ) from None

    return raise_coded


def post_scan_not_inspectable(table: str) -> Callable[[str | None], NoReturn]:
    """The post-scan callback: the check fails closed on a column it cannot read."""

    def raise_coded(column: str | None) -> NoReturn:
        raise _unrepresentable_refusal(
            reasons.runtime.POST_SCAN_COLUMN_NOT_INSPECTABLE, column, table
        ) from None

    return raise_coded


def postmask_not_inspectable(column: str | None) -> NoReturn:
    """The post-mask callback; `column_facts` records the error on that column's tally."""
    raise _unrepresentable_refusal(
        reasons.runtime.POSTMASK_COLUMN_NOT_INSPECTABLE, column, None
    ) from None
