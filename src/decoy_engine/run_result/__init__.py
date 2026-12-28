"""The ``decoy-run-result/v1`` run record: model (write and read) and the status derivation.

The run-record names are re-exported from ``decoy_engine``; the projection names
(``project_tables`` and its fact types) are public here only. The value-free leaf types (``Token``,
``SafeName`` and the rest) are exported here for the sibling ``records`` package, which shares
them; they are not part of the top-level API. The per-table projection lives in
``_project.py``, the progress collector in ``_collect.py`` and the builder in ``_build.py``.
"""

from decoy_engine.run_result._build import (
    FailureInput,
    RouteView,
    RunFacts,
    build_run_result,
    with_params,
)
from decoy_engine.run_result._collect import RunResultCollector
from decoy_engine.run_result._location import recorded_location
from decoy_engine.run_result._model import (
    RUN_RESULT_SCHEMA,
    BaselineLink,
    Check,
    CheckCounts,
    ConfigRef,
    EvidenceLink,
    Hex64,
    InvocationId,
    Links,
    LogLink,
    NativeRoute,
    ParamBinding,
    RelPath,
    RunResult,
    RunResultRead,
    SafeName,
    SafeRef,
    SampleMarker,
    Sha256,
    Token,
    UtcTimestamp,
    Version,
)
from decoy_engine.run_result._outcome import derive_outcome
from decoy_engine.run_result._params import BoundParams, RawParam, bind_params
from decoy_engine.run_result._project import (
    CollectedFacts,
    DeliveryFacts,
    ProjectedTables,
    TableDelivery,
    project_tables,
)
from decoy_engine.run_result._route_names import ROUTE_AUTO_CHUNK, ROUTE_NAMES, route_name

__all__ = [
    "ROUTE_AUTO_CHUNK",
    "ROUTE_NAMES",
    "RUN_RESULT_SCHEMA",
    "BaselineLink",
    "BoundParams",
    "Check",
    "CheckCounts",
    "CollectedFacts",
    "ConfigRef",
    "DeliveryFacts",
    "EvidenceLink",
    "FailureInput",
    "Hex64",
    "InvocationId",
    "Links",
    "LogLink",
    "NativeRoute",
    "ParamBinding",
    "ProjectedTables",
    "RawParam",
    "RelPath",
    "RouteView",
    "RunFacts",
    "RunResult",
    "RunResultCollector",
    "RunResultRead",
    "SafeName",
    "SafeRef",
    "SampleMarker",
    "Sha256",
    "TableDelivery",
    "Token",
    "UtcTimestamp",
    "Version",
    "bind_params",
    "build_run_result",
    "derive_outcome",
    "project_tables",
    "recorded_location",
    "route_name",
    "with_params",
]
