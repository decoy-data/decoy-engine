"""The one column loop of the whole-table route (`generation/synthesize.py`).

`table_column_values` fills one table's `generated` mapping column by column, in the order the
caller passes the columns. It holds the `unique_together` pending pairs, the table's provider
bundle cache and the post-fill pass for `formula` columns with `references`, so a caller gets a
finished mapping and the loop lives in one place.

`synthesize` names are imported inside the function and `synthesize` imports this module inside
`_generate_tables_from_config`. Each side is lazy so the module graph stays acyclic; do not hoist
either import.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from decoy_engine.generation._statistical_column import warn_on_unseen_parents
from decoy_engine.generation._unique import pair_hooks as _pair_hooks
from decoy_engine.generation._unique import unique_pair

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import pyarrow as pa
    from faker import Faker

    from decoy_engine.generation.kinds import BundleCache, LookupList
    from decoy_engine.generation.pool import QualityWarning
    from decoy_engine.generation.statistical import FanoutSpec, StatisticalSpec


def table_column_values(
    table: dict[str, Any],
    columns: list[dict[str, Any]],
    generated: dict[str, list[Any]],
    n: int,
    name: str,
    seed: int,
    derive_key: Any,
    pools: dict[str, pa.Table],
    instance_default_locale: str | None,
    *,
    types: Any,
    numeric: Mapping[tuple[str, str], Any],
    policies: Mapping[tuple[str, str], Any],
    key_columns: Any,
    statistical_specs: dict[tuple[str, str], StatisticalSpec],
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None,
    reference_fanouts: dict[tuple[str, str], FanoutSpec] | None,
    lookup_lists: dict[tuple[str, str], LookupList] | None,
    on_warning: Callable[[QualityWarning], None] | None,
    siblings: list[dict[str, Any]] | None = None,
) -> None:
    """Fill `generated` with one list of `n` values per column of `columns`, in order.

    `siblings` is the column list a column function sees as its table's columns. It defaults to
    `columns`, which is right when the loop runs the whole table. A caller that runs only some
    columns passes the full list.
    """
    from decoy_engine.generation._numeric_typing import aggregate_input
    from decoy_engine.generation._referenced_formula import fill_referenced_formula_columns
    from decoy_engine.generation.synthesize import _generate_column

    bundles: BundleCache = {}  # this table's composite groups; dropped with the table
    # GEN-UNIQUE pair hook: a `unique_together` entry is drawn at its first-declared member's
    # turn; the second member's values wait here until the loop reaches it.
    pending: dict[str, list[Any]] = {}
    pair_hooks = _pair_hooks(table)
    for col in columns:
        cname = col["name"]
        if cname in pending:
            generated[cname] = pending.pop(cname)
        elif cname in pair_hooks:
            first, second = pair_hooks[cname]
            generated[cname], pending[second["name"]] = unique_pair(
                first, second, n, seed, derive_key, pools, table_name=name
            )
        else:
            generated[cname] = _generate_column(
                col,
                n,
                seed,
                derive_key,
                pools,
                instance_default_locale,
                aggregate_input(col, generated, types, name, siblings or columns),
                table_name=name,
                statistical_specs=statistical_specs,
                provider_snapshot=provider_snapshot,
                numeric_type=numeric.get((name, col["name"])),
                reference_fanouts=reference_fanouts,
                lookup_lists=lookup_lists,
                reference_policy=policies.get((name, cname)),
                on_warning=on_warning,
                siblings=columns if siblings is None else siblings,
                bundles=bundles,
                key_columns=key_columns,
            )
            warn_on_unseen_parents(
                col,
                n,
                generated,
                table_name=name,
                statistical_specs=statistical_specs,
                on_warning=on_warning,
            )
    # A `formula` with `references` holds None placeholders until every sibling is final. The
    # post-pass returns before it imports pandas when the table has no such column.
    fill_referenced_formula_columns(columns, generated, seed, derive_key, name, types=types)
