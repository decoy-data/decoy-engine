"""Cross-table generation: the shapes a child column takes from its parent table.

`_cardinality` holds the reference-pool check every non-fitted route calls, the per-parent
bounds repair, the per-batch reference draw and the extra arguments a reference draw is called
with; `_inherit` copies a parent row's column through a foreign key. Callers import the names
from this package.
"""

from __future__ import annotations

from decoy_engine.generation.relational._cardinality import (
    apply_cardinality_bounds,
    check_fitted_bounds,
    check_reference_pool,
    draw_reference_keys,
    reference_draw_extras,
    reference_policies,
)
from decoy_engine.generation.relational._inherit import inherit_edges, inherit_types, inherit_values
from decoy_engine.generation.relational._inherit_stream import (
    ParentRowsRegistry,
    inherit_index_pairs,
    inherit_index_total,
)

__all__ = [
    "ParentRowsRegistry",
    "apply_cardinality_bounds",
    "check_fitted_bounds",
    "check_reference_pool",
    "draw_reference_keys",
    "inherit_edges",
    "inherit_index_pairs",
    "inherit_index_total",
    "inherit_types",
    "inherit_values",
    "reference_draw_extras",
    "reference_policies",
]
