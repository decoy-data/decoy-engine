"""The run-result model a default export checks a stored record against.

A default export removes ``params_fingerprint``, so this model takes ``params`` without it; the
write model requires the two together.

A stored record keeps the words it was written with. Before the backend vocabulary, the native
state read ``pandas`` or ``unified_slice``. Strict export validation must still accept those two
tokens, or an old sealed record would be withheld; every other field and path check is the
writer's own, because this model only widens that one field and relaxes that one pair rule.
"""

from __future__ import annotations

from typing import Literal, cast

from pydantic import BaseModel, model_validator

from decoy_engine.run_result import NativeRoute, RunResult

__all__ = ["RunResultExport"]

# Kept as a literal for the type checker; `test_the_export_states_cover_the_writer_states` fails when
# the writer gains a word this set lacks.
HistoricalNativeState = Literal["native", "arrow", "python", "mixed", "pandas", "unified_slice"]

# The writer's own route model, reached through its field so the record code needs no private name.
_Route = cast("type[BaseModel]", RunResult.model_fields["route"].annotation)


class _ExportNativeRoute(NativeRoute):
    state: HistoricalNativeState | None  # type: ignore[assignment]


class _ExportRoute(_Route):  # type: ignore[misc,valid-type]
    native: _ExportNativeRoute | None


class RunResultExport(RunResult):
    route: _ExportRoute

    @model_validator(mode="after")
    def _params_and_fingerprint_agree(self) -> RunResultExport:
        """Replaces the write model's pair rule of the same name."""
        return self
