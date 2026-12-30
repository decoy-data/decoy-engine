"""parse_pipeline_config: the one route from a raw mapping to a validated PipelineConfig."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from pydantic import BaseModel
from pydantic_core import ValidationError

from decoy_engine.config._delivery import DeliveryConfig
from decoy_engine.config._errors import PipelineConfigError
from decoy_engine.config._pipeline import PipelineConfig
from decoy_engine.config._pre_scan import PreScanConfig, hash_input_of
from decoy_engine.config._relationships import RelationshipConfig
from decoy_engine.config._tables import TableConfig
from decoy_engine.contracts.value_keyed import stamp_value_keyed_faker
from decoy_engine.safe_output import ConfigProblem, validation_problems


def parse_pipeline_config(raw: Any) -> PipelineConfig:
    """Validate ``raw`` into a ``PipelineConfig``.

    Raises:
        PipelineConfigError: with value-free ``problems``. The Pydantic error is not attached
            (``__cause__`` and ``__context__`` are None) because it holds the submitted values.
    """
    problems: tuple[ConfigProblem, ...]
    try:
        return PipelineConfig.model_validate(raw)
    except ValidationError as exc:
        problems = validation_problems(exc)
    # Raised outside the handler so the Pydantic error is not implicit context.
    raise PipelineConfigError.from_problems([_with_column_names(p, raw) for p in problems])


_GENERATE_COLUMN = re.compile(r"tables\[(\d+)\]\.generate_columns\[(\d+)\]")


def _with_column_names(problem: ConfigProblem, raw: Any) -> ConfigProblem:
    """`problem` with the table and column names of the generate column it is in. The location
    holds their positions only; a name the config does not give as text is left out."""
    found = _GENERATE_COLUMN.match(problem.location)
    if found is None:
        return problem
    try:
        table = raw["tables"][int(found[1])]
        names = (table["name"], table["generate_columns"][int(found[2])]["name"])
    except (KeyError, IndexError, TypeError):
        return problem
    if not all(isinstance(name, str) for name in names) or f"column {names[1]!r}" in problem.text:
        return problem
    return replace(problem, text=f"{problem.text} At table {names[0]!r}, column {names[1]!r}.")


def _with_own_columns(table: Mapping[str, Any]) -> dict[str, Any]:
    """``table`` with a copy of each column model in it: validation writes into a model it is
    given, and the caller may hold that model. It copies raw mappings by itself."""
    columns = table["columns"]
    if not isinstance(columns, list | tuple):
        return dict(table)
    return {**table, "columns": [_own_column(column) for column in columns]}


def _own_column(column: Any) -> Any:
    if not isinstance(column, BaseModel):
        return column
    own = column.model_copy()
    held = own.__dict__.get("provider_config")
    if isinstance(held, Mapping):
        own.__dict__["provider_config"] = dict(held)
    return own


def with_stamped_mask_tables(config: Mapping[str, Any]) -> dict[str, Any]:
    """A copy of ``config`` whose mask tables hold the defaults validation writes into a dump.

    For a reader that gets the config as written, after the run: a vault entry is stored under the
    namespace `stamp_value_keyed_faker` filled in. Only the mask tables are parsed, so a caller
    needs no `sources:` block and a later rule on another block cannot make old output unreadable.
    Stamping a dump again changes nothing.
    """
    tables = list(config.get("tables") or [])
    at = [i for i, t in enumerate(tables) if isinstance(t, Mapping) and t.get("columns")]
    problems: tuple[ConfigProblem, ...] = ()
    try:
        # The deep copy: the stamp writes into option values that the parsed table shares.
        parsed = [
            TableConfig.model_validate(_with_own_columns(tables[i])).model_copy(deep=True)
            for i in at
        ]
        stamp_value_keyed_faker(parsed)
    except ValidationError as exc:
        problems = validation_problems(exc)
    except ValueError:  # the stamp refuses an option of the default name, such as `pool_size`
        problems = ()
    else:
        for i, table in zip(at, parsed, strict=True):
            tables[i] = table.model_dump()
        return {**config, "tables": tables}
    if not problems:
        raise PipelineConfigError("a table is invalid: an option of a column cannot be read")
    raise PipelineConfigError.from_problems(problems, prefix="a table is invalid")


def parse_relationship_config(raw: Any, *, prefix: str) -> RelationshipConfig:
    """Validate one declared relationship by the same value-free route as a whole config.

    ``prefix`` heads the error text (for example ``relationship 2 is invalid``), so a caller
    that validates a list names the entry without the submitted values.
    """
    problems: tuple[ConfigProblem, ...]
    try:
        return RelationshipConfig.model_validate(raw)
    except ValidationError as exc:
        problems = validation_problems(exc)
    raise PipelineConfigError.from_problems(problems, prefix=prefix)


def parse_delivery_config(raw: Any) -> DeliveryConfig:
    """Validate the ``delivery`` block by the same value-free route as a whole config."""
    problems: tuple[ConfigProblem, ...]
    try:
        return DeliveryConfig.model_validate(raw)
    except ValidationError as exc:
        problems = validation_problems(exc)
    raise PipelineConfigError.from_problems(problems, prefix="delivery is invalid")


def pre_scan_hash_input(block: Mapping[str, Any] | PreScanConfig | None) -> dict[str, Any] | None:
    """The plan-hash input of a `pre_scan` block, parsed by the same value-free route."""
    if block is None or isinstance(block, PreScanConfig):
        return hash_input_of(block)
    problems: tuple[ConfigProblem, ...]
    try:
        return hash_input_of(PreScanConfig.model_validate(dict(block)))
    except ValidationError as exc:
        problems = validation_problems(exc)
    raise PipelineConfigError.from_problems(problems, prefix="pre_scan is invalid")
