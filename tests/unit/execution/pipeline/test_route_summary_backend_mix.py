"""ROUTE-LABEL-TRUTH E-EV: `RouteSummary.compiled_kernel_ran` and `backend_mix`.

The summary reads the per-column `executed_backend` of all four writers: unified-slice nodes,
chunked columns, and the out-of-core and sequential disposition entries. These cases feed
hand-built `quality_metrics` blocks, so they run on any box. Real runs are in
`tests/native/test_rlt_eev_text_evidence.py` and `tests/parity/test_rlt_eev_dispositions.py`.
"""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.execution import _operator_registry as registry
from decoy_engine.execution._operator_registry import OPERATORS
from decoy_engine.execution._sequential_native import _OPS
from decoy_engine.execution.native import _chunked_evidence
from decoy_engine.execution.out_of_core import _hash_run
from decoy_engine.execution.pipeline import _route_summary, route_summary


def _chunked(*backends: str, admitted: bool = True) -> dict[str, Any]:
    columns = [
        {"column": f"c{i}", "strategy": "x", "planned_backend": b, "executed_backend": b}
        for i, b in enumerate(backends)
    ]
    return {"chunked_route": {"table": "t", "native_admitted": admitted, "columns": columns}}


def _slice(*backends: str) -> dict[str, Any]:
    nodes = {f"n{i}": {"executed_backend": b} for i, b in enumerate(backends)}
    return {"unified_slice_activation": {"nodes": nodes}}


def _entries(key: str, *backends: str) -> dict[str, Any]:
    return {
        key: [
            {"table": "t", "column": f"c{i}", "executed_backend": b} for i, b in enumerate(backends)
        ]
    }


def _full_frame(*backends: str) -> dict[str, Any]:
    cols = [
        {"table": "t", "column": f"c{i}", "executed_backend": b} for i, b in enumerate(backends)
    ]
    return {"full_frame_backends": {"columns": cols}}


# One case per `backend_mix` value, plus the same value reached through each writer.
CASES = [
    pytest.param({}, None, False, id="none-no-evidence"),
    pytest.param(_chunked(), None, False, id="none-empty-lane"),
    pytest.param(_chunked("rust_companion"), "compiled", True, id="compiled-chunked"),
    pytest.param(_chunked("rust_pool_select"), "compiled", True, id="compiled-pool-select"),
    pytest.param(
        _chunked("rust_companion", "arrow_python"), "compiled", True, id="compiled-and-arrow"
    ),
    pytest.param(_slice("rust_companion"), "compiled", True, id="compiled-slice"),
    pytest.param(_chunked("arrow_python"), "arrow", False, id="arrow-chunked"),
    pytest.param(_slice("arrow_python", "arrow_python"), "arrow", False, id="arrow-slice"),
    pytest.param(
        _chunked("rust_companion", "pandas_oracle"), "mixed", True, id="mixed-compiled-python"
    ),
    pytest.param(
        _chunked("arrow_python", "pandas_oracle"), "mixed", False, id="mixed-arrow-python"
    ),
    pytest.param(_chunked("pandas_oracle"), "python", False, id="python-chunked"),
    pytest.param(_slice("made_up_backend"), "python", False, id="python-unknown-name"),
    pytest.param(_full_frame("pandas_oracle"), "python", False, id="python-legacy-full-frame"),
]


@pytest.mark.parametrize(("metrics", "mix", "ran"), CASES)
def test_one_case_per_backend_mix_value(
    metrics: dict[str, Any], mix: str | None, ran: bool
) -> None:
    summary = route_summary(metrics)
    assert summary.backend_mix == mix
    assert summary.compiled_kernel_ran is ran


DISPOSITION_CASES = [
    pytest.param(
        _entries("out_of_core_fpe", "rust_companion"), "compiled", True, id="ooc-fpe-compiled"
    ),
    pytest.param(
        _entries("out_of_core_text_redact", "none"), None, False, id="ooc-no-call-no-evidence"
    ),
    pytest.param(_entries("out_of_core_hash", "python_scalar"), "python", False, id="ooc-python"),
    pytest.param(
        _entries("sequential_group_key", "rust_companion"),
        "compiled",
        True,
        id="sequential-group-key-only",
    ),
    pytest.param(_entries("sequential_hash", "mixed"), "mixed", True, id="sequential-remap-mixed"),
    pytest.param(
        _entries("sequential_hash", "inherited", "none"), None, False, id="sequential-neutral"
    ),
    pytest.param(
        {**_entries("sequential_hash", "python_scalar"), **_chunked("rust_companion")},
        "mixed",
        True,
        id="disposition-joins-the-lane-evidence",
    ),
]


@pytest.mark.parametrize(("metrics", "mix", "ran"), DISPOSITION_CASES)
def test_disposition_entries_are_evidence(
    metrics: dict[str, Any], mix: str | None, ran: bool
) -> None:
    summary = route_summary(metrics)
    assert summary.backend_mix == mix
    assert summary.compiled_kernel_ran is ran


def _declared(path: str, reason: str) -> dict[str, Any]:
    entry = {"table": "t", "column": "c", "path": path, "executed_backend": "python_scalar"}
    return {"sequential_text_mask": [{**entry, "reason": reason}]}


def test_a_preparation_declaration_is_not_execution_evidence() -> None:
    from decoy_engine.execution._sequential_native_ops import PATH_KEY_DECLINED
    from decoy_engine.execution.out_of_core._hash_run import REMAP_DEFERRED

    for metrics in (
        _declared(PATH_KEY_DECLINED, "any_reason"),
        {
            "out_of_core_hash": _declared("fk_remap", f"{REMAP_DEFERRED}:site")[
                "sequential_text_mask"
            ]
        },
    ):
        summary = route_summary(metrics)
        assert (summary.backend_mix, summary.compiled_kernel_ran) == (None, False)
    # A deferred out-of-core entry that the join later minted rows for is evidence.
    minted = _declared("fk_remap", f"{REMAP_DEFERRED}:site")["sequential_text_mask"]
    summary = route_summary({"out_of_core_hash": [{**minted[0], "python_rows": 4}]})
    assert (summary.backend_mix, summary.compiled_kernel_ran) == ("python", False)
    # A sequential REMAP record that ran Python rows is evidence.
    ran = route_summary(_declared("fk_remap", "remap_input_not_arrow"))
    assert ran.backend_mix == "python"


def test_the_declaration_words_are_the_writers_words() -> None:
    from decoy_engine.execution._sequential_native_decisions import PATH_REMAP
    from decoy_engine.execution._sequential_native_ops import PATH_KEY_DECLINED

    assert _route_summary.DECLARED_KEY_PATH == PATH_KEY_DECLINED
    assert _route_summary.DECLARED_REMAP_PATH == PATH_REMAP


def _registered_disposition_keys() -> list[str]:
    ooc = [
        value
        for name, value in vars(_hash_run).items()
        if name.endswith("_DISPOSITION_KEY") and isinstance(value, str)
    ]
    return sorted({*ooc, *(op.disposition_key for op in _OPS.values())})


@pytest.mark.parametrize("key", _registered_disposition_keys())
def test_every_registered_disposition_key_is_read(key: str) -> None:
    # The keys come from the writers' own registries, not a list in this file, so a strategy
    # added to either route is covered or this case turns red.
    summary = route_summary(_entries(key, "rust_companion"))
    assert summary.compiled_kernel_ran is True
    assert summary.backend_mix == "compiled"


def test_the_registries_include_the_keys_the_slice_names() -> None:
    keys = set(_registered_disposition_keys())
    assert "sequential_group_key" in keys
    assert {"out_of_core_fpe", "out_of_core_text_redact", "out_of_core_text_mask"} <= keys


@pytest.mark.parametrize(
    "block",
    [
        "not a list",
        ["not a mapping"],
        [{"executed_backend": True}],
        [{"executed_backend": None}],
        [{"column": "c"}],
        None,
    ],
)
def test_a_malformed_disposition_block_is_ignored(block: Any) -> None:
    summary = route_summary({"sequential_hash": block, "out_of_core_hash": block})
    assert summary.backend_mix is None
    assert summary.compiled_kernel_ran is False


def test_a_declined_table_reports_the_python_it_ran() -> None:
    # A table the native route declined ran every column on pandas, whatever it planned.
    summary = route_summary(_chunked("pandas_oracle", admitted=False))
    assert summary.backend_mix == "python"
    assert summary.compiled_kernel_ran is False


def test_the_compiled_set_is_one_set() -> None:
    derived = frozenset(
        spec.planned_backend for spec in OPERATORS.values() if spec.required_kernel is not None
    )
    assert derived == registry.COMPILED_BACKENDS
    assert _route_summary.COMPILED_BACKENDS is registry.COMPILED_BACKENDS
    assert _chunked_evidence.COMPILED_BACKENDS is registry.COMPILED_BACKENDS
    assert {"rust_companion", "rust_pool_select"} <= derived
    assert "arrow_python" not in derived


def test_the_disposition_words_are_the_writers_words() -> None:
    from decoy_engine.execution._sequential_native import INHERITED
    from decoy_engine.execution._sequential_native_decisions import MIXED

    assert _route_summary.MIXED_DISPOSITION == MIXED
    assert INHERITED in _route_summary._NO_BACKEND_EVIDENCE


def _split_entry(dispatched: bool, rows: int | None) -> dict[str, Any]:
    return {
        "auto_chunk": {"tables": [{"table": "t", "dispatched": dispatched, "source_rows": rows}]}
    }


def test_a_record_without_a_route_plan_reports_only_witnessed_backends() -> None:
    # Compat pin changed (ROA E2 r4): the reader used to add `pandas_oracle` for an undispatched
    # split table with rows. Source rows say nothing about what ran, so it no longer guesses.
    assert route_summary(_split_entry(False, 5)).executed_backends == ()
    assert route_summary(_split_entry(False, 0)).executed_backends == ()
    compiled = {**_split_entry(False, 5), **_chunked("rust_companion")}
    summary = route_summary(compiled)
    assert (summary.executed_backends, summary.backend_mix) == (("rust_companion",), "compiled")


def test_a_record_with_a_route_plan_reads_the_evidence_block_not_the_guess() -> None:
    plan = {"route_plan": {"route": "full_frame", "lane": "chunked", "transitions": []}}
    assert route_summary({**_split_entry(False, 5), **plan}).executed_backends == ()
    both = {**_split_entry(False, 5), **plan, **_full_frame("pandas_oracle")}
    assert route_summary(both).executed_backends == ("pandas_oracle",)
