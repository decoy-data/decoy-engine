"""AT-P6: the projection names are public on ``decoy_engine.run_result``; the root re-exports only the names PROP-SURFACE W0 publishes."""

from __future__ import annotations

import decoy_engine
import decoy_engine.run_result as run_result

NEW = (
    "CollectedFacts",
    "DeliveryFacts",
    "ProjectedTables",
    "RunResultCollector",
    "TableDelivery",
    "project_tables",
)


def test_package_exports() -> None:
    for name in NEW:
        assert name in run_result.__all__
        assert hasattr(run_result, name)
    # PROP-SURFACE W0 publishes TableDelivery at the root (wide plan, slice C2); no other.
    assert set(NEW) & set(decoy_engine.__all__) == {"TableDelivery"}


BUILD = (
    "BaselineLink",
    "ConfigRef",
    "EvidenceLink",
    "FailureInput",
    "Links",
    "LogLink",
    "NativeRoute",
    "RouteView",
    "RunFacts",
    "build_run_result",
)


def test_build_exports() -> None:
    for name in BUILD:
        assert name in run_result.__all__
        assert hasattr(run_result, name)
    # PROP-SURFACE W0 publishes ConfigRef, Links and NativeRoute at the root (wide plan, slice C2); no other.
    assert set(BUILD) & set(decoy_engine.__all__) == {"ConfigRef", "Links", "NativeRoute"}
