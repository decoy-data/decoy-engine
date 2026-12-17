"""Pipeline-spine route clusters. RUN-STREAM's strict `stream` requirement lives in `_stream`.

The host CPU probe, the run's thread-count resolver, the route summary, the resident lower bound and verdict, and the shared cgroup mapping are exported here so other packages do not import
the private modules.
"""

import importlib
from typing import TYPE_CHECKING, Any

from decoy_engine.execution.pipeline._cgroup import (
    CgroupMappingError,
    Mount,
    parse_membership,
    parse_mountinfo,
    relative_to_root,
    select_mount,
)
from decoy_engine.execution.pipeline._host import (
    detect_usable_cpus,
    native_thread_clamp,
    native_threads_for_run,
    run_native_threads,
    run_native_threads_budget,
)
from decoy_engine.execution.pipeline._resident_bytes import (
    TableBytesSpec,
    caller_table_spec,
    fit_bound_bytes,
    lazy_spec,
    lower_bound_bytes,
    resident_spec,
)
from decoy_engine.execution.pipeline._resident_fit import (
    INSUFFICIENT,
    ResidentFit,
    check_pre_read,
    check_pre_transform,
    check_readback,
    kill_ceiling,
    require_resident_fit,
    store_resident_fit,
)
from decoy_engine.execution.pipeline._route_summary import (
    RouteDecline,
    RouteSummary,
    route_summary,
)
from decoy_engine.execution.pipeline._run_tuning import RunTuning

if TYPE_CHECKING:
    from decoy_engine.execution.pipeline._column_partition import (
        ColumnPartition,
        group_drivers_into_python,
        partition_columns,
        plan_for_nodes,
    )
    from decoy_engine.execution.pipeline._mixed_columns import assemble_mixed, merge_half_warnings

# Lazy: the partition and the assembler import the carry analysis, which imports this package's
# siblings, so an eager import here is a cycle.
_LAZY = {
    "ColumnPartition": "_column_partition",
    "group_drivers_into_python": "_column_partition",
    "partition_columns": "_column_partition",
    "plan_for_nodes": "_column_partition",
    "assemble_mixed": "_mixed_columns",
    "merge_half_warnings": "_mixed_columns",
}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(importlib.import_module(f"{__name__}.{module}"), name)


__all__ = [
    "INSUFFICIENT",
    "CgroupMappingError",
    "ColumnPartition",
    "Mount",
    "ResidentFit",
    "RouteDecline",
    "RouteSummary",
    "RunTuning",
    "TableBytesSpec",
    "assemble_mixed",
    "caller_table_spec",
    "check_pre_read",
    "check_pre_transform",
    "check_readback",
    "detect_usable_cpus",
    "fit_bound_bytes",
    "group_drivers_into_python",
    "kill_ceiling",
    "lazy_spec",
    "lower_bound_bytes",
    "merge_half_warnings",
    "native_thread_clamp",
    "native_threads_for_run",
    "parse_membership",
    "parse_mountinfo",
    "partition_columns",
    "plan_for_nodes",
    "relative_to_root",
    "require_resident_fit",
    "resident_spec",
    "route_summary",
    "run_native_threads",
    "run_native_threads_budget",
    "select_mount",
    "store_resident_fit",
]
