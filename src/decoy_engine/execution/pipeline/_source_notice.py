"""What a finished run says about the shape of its source files: lines of a fixed-width file that
differ in length from the first line. The count comes from the one fixed-width parser, which
records it once per table (`profile._fixed_width_spread`); this adds the warning to the result."""

from __future__ import annotations

import dataclasses
from typing import Any

from decoy_engine import reasons
from decoy_engine.generation.pool import QualityWarning
from decoy_engine.profile._fixed_width_spread import recorded_spreads

_MEANING = (
    "Lines of this fixed-width source differ in length from its first line. A value may have "
    "shifted into the next column."
)


def with_line_length_notice(result: Any) -> Any:
    """`result` with one warning for each fixed-width table whose lines differ in length."""
    spreads = recorded_spreads()
    if not spreads:
        return result
    notices = tuple(
        QualityWarning(
            code=reasons.warning.FIXED_WIDTH_LINE_LENGTHS_DIFFER,
            provider="fixed_width",
            detail={
                "table": table,
                "rows": spread.rows,
                "first_line": spread.first_line,
                "message": _MEANING,
            },
        )
        for table, spread in spreads.items()
    )
    return dataclasses.replace(result, warnings=(*result.warnings, *notices))
