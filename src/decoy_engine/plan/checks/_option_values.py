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
from decimal import Decimal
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
    NullMeans,
    OptionRow,
    OptionSpec,
    OptionType,
    joined_names,
)
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan.checks._strategy_sites import StrategySite

__all__ = ["check_option_values", "valid_values"]


def _has_type(value: Any, kind: OptionType) -> bool:
    if kind is OptionType.BOOLEAN:
        return type(value) is bool
    if kind is OptionType.WHOLE_NUMBER:
        return type(value) is int
    if kind is OptionType.NUMBER:
        return isinstance(value, (float, Decimal))
    if kind is OptionType.TEXT:
        return isinstance(value, str)
    if kind is OptionType.LIST:
        return isinstance(value, (list, tuple))
    if kind is OptionType.MAPPING:
        return isinstance(value, Mapping)
    return True


def valid_values(spec: OptionSpec) -> object:
    """What `spec` accepts, in words."""
    if spec.valid is not None:
        return spec.valid
    if spec.choices:
        return SafeText.literal_template(
            "one of {choices}", texts={"choices": joined_names(spec.choices)}
        )
    return SafeText.const("true or false")


def _names_no_column(
    spec: OptionSpec, value: Any, written: Mapping[str, Any], site: StrategySite
) -> bool:
    """Whether `value` has to name a column that the table declares, and does not."""
    if not spec.names_column:
        return False
    if spec.any_text_when is not None:
        other, any_text = spec.any_text_when
        if written.get(other) == any_text:
            return False
    columns = site.table_entry.get("columns") or ()
    return value not in [col.get("name") for col in columns if isinstance(col, Mapping)]


def _value_problem(
    spec: OptionSpec, written: Mapping[str, Any], site: StrategySite, adapter: Any
) -> str | None:
    """The reason code of the value of `spec`, or None when the strategy can use it."""
    key = str(spec.name)
    value: Any = written.get(key)
    not_set = key not in written or (value is None and spec.null is NullMeans.NOT_SET)
    if spec.required and value in (None, "", []):
        return spec.missing or spec.reason
    if not_set:
        return None
    if not any(_has_type(value, kind) for kind in spec.types):
        return spec.reason
    if spec.choices and value not in map(str, spec.choices):
        return spec.reason
    if (spec.minimum is not None and value < spec.minimum) or (
        spec.maximum is not None and value > spec.maximum
    ):
        return spec.reason
    if _names_no_column(spec, value, written, site):
        return spec.reason
    if adapter is not None and key == "locale":
        from decoy_engine.providers_v2 import locale_is_served

        return None if locale_is_served(site.provider, adapter, value) else spec.reason
    return spec.rule(written) if spec.rule is not None else None


def _refusal(at: ConfigPosition, row: OptionRow, spec: OptionSpec, code: str) -> PlanCompileError:
    texts = {"name": row.name, "option": spec.name, "valid": valid_values(spec)}
    if spec.required and code == spec.missing:
        text = SafeText.literal_template(
            "The {name} strategy needs the option {option}: {valid}.", texts=texts
        )
        refusal = config_refusal(at, Problem.MISSING, expected=Expected.FIELD_PRESENT)
    else:
        text = SafeText.literal_template(
            "The option {option} of the {name} strategy must be {valid}.", texts=texts
        )
        refusal = config_refusal(at, Problem.NOT_ALLOWED)
    return refusal_error(reasons.plan.STRATEGY_OPTION_VALUE_REASONS[code], refusal, text=text)


def check_option_values(
    row: OptionRow, site: StrategySite, segments: tuple[Any, ...], adapter: Any
) -> None:
    """Refuse the first option of `site` whose value the strategy cannot use.

    `segments` is the place of the option mapping. `adapter` draws for the provider of a `faker`
    site and answers which locales it has. A site without options is judged as an empty mapping, so
    an option it needs is reported.

    Raises:
        PlanCompileError: the reason of the option's description.
    """
    written = row.written(site.config) if isinstance(site.config, Mapping) else {}
    for spec in row.specs:
        code = None
        if spec.checked is Checked.ROW:
            code = _value_problem(spec, written, site, adapter)
        elif spec.missing is not None and written.get(str(spec.name)) in (None, "", []):
            code = spec.missing
        if code is not None:
            at = config_root_position(*segments, str(spec.name))
            raise _refusal(at, row, spec, code)
