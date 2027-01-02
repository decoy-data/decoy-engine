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

from decoy_engine._execution_error import (
    approved_path,
    checked_message,
    install_text,
    refusal_reduce,
    refuse_overrides,
    resolve_code,
)
from decoy_engine._safe_text._name import approve_name
from decoy_engine.errors import DecoyError
from decoy_engine.reasons import TypeProblem, type_problem_text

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
        reference: a second column the refusal is about (the column a `when:` compares), for a
            caller that names it. Kept only when it passes `approve_name`, else None. A
            `(table, column)` pair is kept as "table.column" when each name passes alone.
        problem: the kind of a type mismatch, a value of `reasons.TypeProblem`, else None. Its
            fixed text is then the text.
    """

    _FIELDS: tuple[str, ...] = ("path", "reference", "problem")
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
        reference: object = None,
        problem: object = None,
    ) -> None:
        del message  # dropped: free text never reaches the public text
        self.path = approved_path(path)
        self.reference = _approved_reference(reference)
        self.problem = TypeProblem.token(problem)
        self.code = resolve_code(type(self), code)
        if self.problem is not None:
            text = type_problem_text(self.problem)
        install_text(self, self.code, text)

    def __reduce__(self) -> tuple[Any, ...]:
        return refusal_reduce(self)


def _approved_reference(reference: object) -> str | None:
    """`approve_name(reference)`, or for a `(table, column)` pair the two names joined once each
    passes alone: two valid names can be longer together than the limit of one name."""
    if isinstance(reference, tuple) and len(reference) == 2:
        parts = [approve_name(part) for part in reference]
        return ".".join(p for p in parts if p is not None) if None not in parts else None
    return approve_name(reference)


def refusal_error(
    code: str,
    refusal: Refusal,
    *,
    text: object = None,
    reference: object = None,
    problem: object = None,
) -> PlanCompileError:
    """The compile error for a built refusal: its key as the path, the code's summary, or the
    `SafeText` given as ``text``, as the text.

    The one mapping from `config_refusal` output to `PlanCompileError`. Pass the registered symbol
    as ``code`` so its namespace survives when it is not a plan reason. The detail is passed as
    the legacy message, which the summary-only core drops."""
    return PlanCompileError(
        code=code,
        path=refusal.key,
        message=refusal.detail,
        text=text,
        reference=reference,
        problem=problem,
    )
