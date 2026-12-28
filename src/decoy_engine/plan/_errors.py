"""PlanCompileError: typed error type for compile-time plan validation failures.

Carries a `code` (machine-readable, used by callers to route errors to
UI fields or CLI exit semantics), `path` (the YAML location where the
error was detected; None when the error is global), and a human-readable
message.

S1 ships five `code` values out of the 9-row compile-check ownership
table. S2 will subclass this with `NamespaceConfigError` per the S2 spec
TODO 5 resolution; S3-S13 add new codes following the same naming
convention (snake_case, suffixed with `_invalid` / `_missing` /
`_unsupported` as appropriate).

Callers catch `except PlanCompileError as e:` and inspect `e.code` and
`e.path`; `e.message` is the code's summary. Subclass-not-peer convention means
`except PlanCompileError` catches every compile-time error type.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from decoy_engine import reasons
from decoy_engine._execution_error import (
    approved_path,
    checked_message,
    install_text,
    refusal_reduce,
    refuse_overrides,
    resolve_code,
)
from decoy_engine._safe_text import SafeText
from decoy_engine._safe_text._name import approve_name
from decoy_engine.errors import DecoyError

if TYPE_CHECKING:
    from decoy_engine._config_text import Refusal


class PlanCompileError(DecoyError):
    """Raised by `compile_plan` on validation failure.

    Args:
        code: machine-readable error code (e.g. "namespace_ambiguity",
            "unknown_provider", "fk_cycle"), resolved to its registered identity by
            the shared family rule (`_execution_error.resolve_code`).
        path: YAML location of the offending input, in dotted form
            (e.g. "tables.customers.columns.customer_id"). Kept only when every
            segment passes `approve_name`, else None. None for global errors.
        message: accepted for old call sites and dropped. The text is the code's
            catalog summary, or the exact ``SafeText`` passed as ``text``.
    """

    _FIELDS: tuple[str, ...] = ("path",)
    message = property(checked_message)

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        refuse_overrides(cls)

    def __init__(
        self,
        code: str,
        path: str | None = None,
        message: str = "",
        *,
        text: object = None,
    ) -> None:
        del message  # dropped: free text never reaches the public text
        self.path = approved_path(path)
        self.code = resolve_code(type(self), code)
        install_text(self, self.code, text)

    def __reduce__(self) -> tuple[Any, ...]:
        return refusal_reduce(self)


def refusal_error(code: str, refusal: Refusal, *, text: object = None) -> PlanCompileError:
    """The compile error for a built refusal: its key as the path, the code's summary, or the
    `SafeText` given as ``text``, as the text.

    The one mapping from `config_refusal` output to `PlanCompileError`. Pass the registered symbol
    as ``code`` so its namespace survives when it is not a plan reason. The detail is passed as
    the legacy message, which the summary-only core drops."""
    return PlanCompileError(code=code, path=refusal.key, message=refusal.detail, text=text)


class WhenTypeError(PlanCompileError):
    """A `when:` condition that compares a text column with a number, or a number column with
    quoted text, so it can never match. ``.path`` is the condition's place (table and column) and
    ``.reference`` the column it compares, None when that name fails `approve_name`. The text says
    which edit repairs it, and holds no part of the condition."""

    _FIELDS = ("reference",)

    def __init__(self, *, table: object, column: object, reference: object, text_column: bool):
        self.reference = approve_name(reference)
        super().__init__(
            code=reasons.plan.WHEN_LITERAL_TYPE_MISMATCH,
            path=f"tables.{table}.columns.{column}.when",
            text=_TEXT_WITH_NUMBER if text_column else _NUMBER_WITH_TEXT,
        )


_TEXT_WITH_NUMBER = SafeText.const(
    "The when: condition compares a text column with a number, so it can never match. Put the "
    "number in quotes, or declare the column as a number with logical_type."
)
_NUMBER_WITH_TEXT = SafeText.const(
    "The when: condition compares a number column with quoted text, so it can never match. "
    "Remove the quotes."
)
