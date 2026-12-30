"""The refusal of a `reference` column whose parent the config does not hold."""

from __future__ import annotations

from pydantic_core import ValidationError

from decoy_engine.errors import ConfigRuleError


def reference_refusal(at: tuple[int, int], option: str, message: str) -> ValidationError:
    """The error placed at `option` of generate column `at` (table and column index). `message`
    holds names from the config only."""
    where = ("tables", at[0], "generate_columns", at[1], option)
    return ValidationError.from_exception_data(
        "PipelineConfig",
        [
            {
                "type": "value_error",
                "loc": where,
                "input": None,
                "ctx": {"error": ConfigRuleError(message)},
            }
        ],
    )
