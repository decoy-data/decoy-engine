"""A `derive` may not carry a column that Decoy changes or removes into an unnamed new column.

Table transforms run before masking, and a new column with no entry under `columns` is written as
made. So a derive target needs its own entry unless every column it reads, through other derives
too, is plainly unchanged. The test is strict on purpose: it does not try to prove what a strategy
hides. A column is plainly unchanged when its entry is absent or a bare `passthrough`, it is not
dropped later, no relationship names it and no other entry writes it.

One function, called wherever transforms can produce output: the plan compile, the config check
without data, the public transform helper and the sequential runner. It reads the config only.
"""

from __future__ import annotations

import dataclasses
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, config_refusal, config_root_position
from decoy_engine.config import PipelineConfigError, refuse_config_names
from decoy_engine.config._tables import ColumnConfig, generate_columns_of
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.plan._checks_correctness import check_vault_columns
from decoy_engine.plan._errors import refusal_error
from decoy_engine.plan.column_access import handler_written_columns, predicate_names
from decoy_engine.safe_output import SafeText

__all__ = ["check_derived_targets", "derived_target_notices"]

# The keys a `passthrough` entry may hold and still leave the column as the source has it. The
# declared type says how the user chose to read and show the column.
PLAIN_ENTRY_KEYS = frozenset(
    {"name", "strategy", "logical_type", "parse_format", "sentinel_to_null", "error_policy"}
)
# Every other key of an entry. At the model's default it says nothing; set, the column is not
# plain. A new model field has to be put into one of the two sets.
NOT_PLAIN_ENTRY_KEYS = frozenset(
    {
        "provider",
        "namespace",
        "cardinality_mode",
        "deterministic",
        "scale",
        "provider_config",
        "coherent_with",
        "backend_type",
        "backend_version",
        "pool_size",
        "vault",
        "allow_collisions",
        "dtype",
        "when",
        "output_format",
    }
)


def check_entry_columns(config: dict[str, Any], registry: Any) -> None:
    """The config-only checks of what a column entry promises: a vault entry that can work, and
    an entry for each derived column that needs one."""
    check_vault_columns(config)
    check_derived_targets(config, registry=registry)


def check_derived_targets(
    config: Mapping[str, Any], *, table: str | None = None, registry: Any = None
) -> None:
    """Raise `PlanCompileError` for the first derive target that needs an entry and has none.
    `table` narrows the check to one table, for a caller that transforms only that one."""
    for table_name, column, entry in _hidden_targets(config, table, registry):
        if entry is None:
            at = config_root_position("tables", Name(table_name), "columns", Name(column))
            raise refusal_error(
                reasons.plan.DERIVED_COLUMN_NEEDS_ENTRY,
                config_refusal(at, Problem.NOT_ALLOWED),
                text=SafeText.const(
                    "A new column is made from a column that Decoy changes or removes. Add the new "
                    "column under `columns`: give it a rule, or `passthrough` to keep the values "
                    "as made."
                ),
                reference=column,
            )


def derived_target_notices(
    config: Mapping[str, Any], *, registry: Any = None
) -> tuple[QualityWarning, ...]:
    """One warning for each derive target that is kept by `passthrough` although it is made from
    a column that Decoy changes or removes. It names the table and the new column, no value.
    A name that reads as a credential is refused first, as a compile refuses it."""
    refuse_config_names(config)
    return tuple(
        QualityWarning(
            reasons.warning.DERIVED_PASSTHROUGH_OF_HIDDEN,
            "transforms",
            column=column,
            detail={"table": table_name},
        )
        for table_name, column, entry in _hidden_targets(config, None, registry)
        if entry is not None and entry.get("strategy") == "passthrough"
    )


def checked_derived_notices(
    config: Mapping[str, Any], *, registry: Any = None
) -> tuple[QualityWarning, ...]:
    """The check, then the notices: everything that can refuse, for a runner to call before it
    loads or writes anything."""
    check_derived_targets(config, registry=registry)
    return derived_target_notices(config, registry=registry)


def attach_notices(result: Any, notices: tuple[QualityWarning, ...]) -> Any:
    """A run's result with `notices`, each of them once."""
    new = tuple(notice for notice in notices if notice not in result.warnings)
    if not new:
        return result
    return dataclasses.replace(result, warnings=(*result.warnings, *new))


def with_derived_notices(result: Any, config: Mapping[str, Any], registry: Any) -> Any:
    """A run's result with its notices about kept derive targets."""
    return attach_notices(result, derived_target_notices(config, registry=registry))


def _hidden_targets(
    config: Mapping[str, Any], only: str | None, registry: Any
) -> Iterator[tuple[str, str, Mapping[str, Any] | None]]:
    """(table, column, its entry or None) for each derive target that reaches the output and is
    made from a column that is not plain."""
    keys = _relationship_columns(config)
    for table in config.get("tables") or ():
        if not isinstance(table, Mapping) or not table.get("transforms"):
            continue
        _require_text_names(table.get("name"), table["transforms"])
        name = str(table.get("name"))
        if (only is not None and name != only) or generate_columns_of(table):
            continue
        entries = [
            e
            for e in table.get("columns") or ()
            if isinstance(e, Mapping) and isinstance(e.get("name"), str)
        ]
        # A new column has its own entry only under its exact name; a look-alike is another name.
        own = {e["name"]: e for e in entries}
        changed = _changed_columns(entries, registry)
        if changed is not None and keys is not None:
            changed |= keys.get(name, set())
        else:
            changed = None
        for column, plain in _derived_bindings(table["transforms"], changed).items():
            if not plain:
                yield name, column, own.get(column)


def _require_text_names(table: Any, ops: Sequence[Any]) -> None:
    """A table name and a derived column name go into errors and warnings, so each must be text."""
    targets = (
        op.get("column") for op in ops if isinstance(op, Mapping) and op.get("op") == "derive"
    )
    if not all(isinstance(name, str) for name in (table, *targets)):
        raise PipelineConfigError("A table name and a derived column name must each be text.")


def _derived_bindings(ops: Sequence[Any], changed: set[str] | None) -> dict[str, bool]:
    """{derive target that survives the ops: whether everything it reads is plain}. `changed` are
    the columns an entry or a relationship changes, or None when that cannot be told."""
    derived: dict[str, bool] = {}
    for position, op in enumerate(ops):
        kind = op.get("op") if isinstance(op, Mapping) else None
        if kind == "drop_column":
            for dropped in op.get("columns") or ():
                derived.pop(str(dropped), None)
        elif kind == "derive":
            read = predicate_names(str(op.get("expression")))
            gone = _dropped_after(ops, position)
            # What an expression reads is matched by the folded name, and two bindings that fold to
            # one name are plain only when both are.
            unplain = {_nfkc(n) for n, plain in derived.items() if not plain}
            derived[str(op.get("column"))] = read is not None and (
                not read
                or (
                    changed is not None
                    and all(n not in changed and n not in gone and n not in unplain for n in read)
                )
            )
    return derived


def _dropped_after(ops: Sequence[Any], position: int) -> set[str]:
    return {
        _nfkc(str(column))
        for op in ops[position + 1 :]
        if isinstance(op, Mapping) and op.get("op") == "drop_column"
        for column in op.get("columns") or ()
    }


def _changed_columns(entries: Sequence[Mapping[str, Any]], registry: Any) -> set[str] | None:
    """The folded names an entry changes: every column a handler writes, and each entry's own
    column unless it is a bare passthrough. Every entry counts, so a look-alike cannot replace
    another. None when an entry's writes cannot be named."""
    if registry is None:
        from decoy_engine.providers_v2 import get_default_registry

        registry = get_default_registry()
    written = handler_written_columns(entries, registry)
    if written is None:
        return None
    own = (entry["name"] for entry in entries if not _is_plain_entry(entry))
    return {_nfkc(name) for name in (*written, *own)}


def _is_plain_entry(entry: Mapping[str, Any]) -> bool:
    if entry.get("strategy") != "passthrough":
        return False
    return all(key in PLAIN_ENTRY_KEYS or _is_default(key, value) for key, value in entry.items())


def _is_default(key: str, value: Any) -> bool:
    field = ColumnConfig.model_fields.get(key)
    return field is not None and value == field.get_default(call_default_factory=True)


def _relationship_columns(config: Mapping[str, Any]) -> dict[str, set[str]] | None:
    """{table: the columns a relationship names on either end}, or None when one does not parse."""
    named: dict[str, set[str]] = {}
    for relationship in config.get("relationships") or ():
        if not isinstance(relationship, Mapping):
            return None
        ends = [relationship.get("parent"), *(relationship.get("children") or ())]
        for end in ends:
            columns = end.get("columns") if isinstance(end, Mapping) else None
            if not isinstance(columns, (list, tuple)):
                return None
            folded = {_nfkc(str(c)) for c in columns}
            table = str(end.get("table"))
            named[table] = named.get(table, set()) | folded
    return named


def _nfkc(name: str) -> str:
    return unicodedata.normalize("NFKC", name)
