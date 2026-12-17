"""The one rethrow choice for a memory or resource failure met while converting Arrow and pandas.

Both conversion directions classify a failure with `fileaccess.classified_failure` and call this
after their handler has closed. A raised twin carries fixed text and no chain, so no cell text
can ride on `__cause__` or `__context__`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from decoy_engine.fileaccess import ClassifiedFailure


def raise_resource(failure: ClassifiedFailure | None, original: BaseException) -> None:
    """Raise a memory or resource failure value-free; return for any other kind.

    `fresh` carries no chain and fixed text; a type that cannot be rebuilt keeps the original
    object. A text-memory failure returns: the caller reports it as a column failure."""
    if failure is None or failure.kind == "text_memory":
        return
    if failure.fresh is not None:
        raise failure.fresh
    raise original


def raise_if_resource(exc: Exception) -> None:
    """`raise_resource` for an exception the caller has not classified yet."""
    from decoy_engine.fileaccess import classified_failure  # late: fileaccess imports this tree

    raise_resource(classified_failure(exc), exc)
