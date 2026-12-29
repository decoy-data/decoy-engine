"""Whether the value of a strategy option is one the strategy can use, judged from its description.

The description is the option's `OptionSpec` in `transforms.option_lists`. This module judges the
options with `Checked.ROW`; the others have an owner with a check of its own, or none yet. An option
with a `missing` reason is reported when it is not set, whoever judges its value. It has no
list of strategies or values. `check_strategy_options` calls it for every column and nested child
after the narrower checks, so their reason codes stay.

A refusal names the strategy, the option and the valid values. Its path names the table and the
column. The value that was written can be user text, so it is never shown.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Expected,
    Problem,
    config_refusal,
    config_root_position,
)
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.option_row import (
    Checked,
    OptionProblem,
    OptionRow,
    OptionSpec,
    joined_names,
)
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan.checks._strategy_sites import StrategySite

__all__ = ["check_option_values", "valid_values"]


def valid_values(spec: OptionSpec) -> object:
    """What `spec` accepts, in words."""
    if spec.valid is not None:
        return spec.valid
    if spec.choices:
        return SafeText.literal_template(
            "one of {choices}", texts={"choices": joined_names(spec.choices)}
        )
    return SafeText.const("true or false")


def _site_problem(
    spec: OptionSpec, written: Mapping[str, Any], site: StrategySite, adapter: Any
) -> bool:
    """Whether a value that `OptionSpec.problem` accepts does not fit the table or the adapter."""
    value: Any = written.get(str(spec.name))
    if value is None:
        return False
    if spec.names_column and spec.owner is None:
        when = spec.any_text_when
        if when is None or written.get(when.option) != when.value:
            columns = site.table_entry.get("columns") or ()
            return value not in [col.get("name") for col in columns if isinstance(col, Mapping)]
    if adapter is not None and str(spec.name) == "locale":
        from decoy_engine.providers_v2 import locale_is_served

        return not locale_is_served(site.provider, adapter, value, written)
    return False


def _refusal(
    at: ConfigPosition, reader: object, spec: OptionSpec, found: OptionProblem
) -> PlanCompileError:
    valid = valid_values(spec) if found.valid is None else found.valid
    texts = {"reader": reader, "option": spec.name, "valid": valid}
    if spec.required and found.reason == spec.missing:
        text = SafeText.literal_template(
            "The option {option} is required by {reader}: {valid}.", texts=texts
        )
        refusal = config_refusal(at, Problem.MISSING, expected=Expected.FIELD_PRESENT)
    else:
        text = SafeText.literal_template(
            "The option {option} of {reader} must be {valid}.", texts=texts
        )
        refusal = config_refusal(at, Problem.NOT_ALLOWED)
    return refusal_error(
        reasons.plan.STRATEGY_OPTION_VALUE_REASONS[found.reason], refusal, text=text
    )


def check_option_values(
    row: OptionRow,
    reader: object,
    written: Mapping[str, Any],
    segments: tuple[Any, ...],
    site: StrategySite,
    adapter: Any = None,
) -> None:
    """Refuse the first option of `row` whose value its `reader` cannot use.

    `written` holds the known options that the mapping at `segments` sets, those of a sibling row
    included. `adapter` draws for the provider of a `faker` site and answers which locales it has.
    A mapping that is not there is an empty one, so an option it needs is reported.

    Raises:
        PlanCompileError: the reason of the option's description.
    """
    for spec in row.specs:
        found = None
        if spec.checked is Checked.ROW:
            found = spec.problem(written)
            if found is None and _site_problem(spec, written, site, adapter):
                found = OptionProblem(spec.reason)
        elif spec.missing is not None and spec.not_given(written):
            found = OptionProblem(spec.missing)
        if found is not None:
            at = config_root_position(*segments, str(spec.name))
            raise _refusal(at, reader, spec, found)
