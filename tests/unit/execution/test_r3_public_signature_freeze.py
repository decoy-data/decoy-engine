"""R3 acceptance test 2: the public `run_pipeline` signature is frozen.

Plan: docs/plans/2026-10-10-r3-run-context-route-executors.md section 6, test 2.
`run_pipeline` is public API (`decoy_engine/__init__.py`), governed by the compatibility
contract and called across repos. R3 builds an internal `PipelineRunContext` from these same
arguments; it must not add, remove, rename, reorder or re-default one. The table below was
read off origin/main @ ac6a0e8e. A change to it is an API change that needs its own plan.

This is separate from the context-boundary test (test 4), which covers the internal
`maybe_run_unified_slice` boundary.
"""

from __future__ import annotations

import inspect

import pytest

import decoy_engine
from decoy_engine.execution import run_pipeline as execution_run_pipeline
from decoy_engine.execution._pipeline import run_pipeline

# (name, kind, default repr, annotation string)
FROZEN_PARAMETERS: tuple[tuple[str, str, str, str], ...] = (
    ("config", "POSITIONAL_OR_KEYWORD", "<required>", "dict[str, Any]"),
    ("sources", "POSITIONAL_OR_KEYWORD", "None", "Mapping[str, pa.Table | LazySource] | None"),
    ("engine_version", "KEYWORD_ONLY", "<required>", "str"),
    ("registry", "KEYWORD_ONLY", "None", "ProviderRegistry | None"),
    ("derive_key", "KEYWORD_ONLY", "None", "Any"),
    ("instance_default_locale", "KEYWORD_ONLY", "None", "str | None"),
    ("vault_writer", "KEYWORD_ONLY", "None", "Any"),
    # token_vault_writer: additive keyword-only param for the B-6 tokenization
    # write-seam (2026-10-26). Backward compatible (optional, keyword-only);
    # recorded in docs/compatibility-contract.md section 3.4.
    ("token_vault_writer", "KEYWORD_ONLY", "None", "Any"),
    ("fidelity_report", "KEYWORD_ONLY", "False", "bool"),
    ("post_validation", "KEYWORD_ONLY", "False", "bool"),
    ("post_validation_skip", "KEYWORD_ONLY", "None", "list[str] | None"),
    ("post_validation_sample_size", "KEYWORD_ONLY", "100", "int"),
    ("post_validation_enforce", "KEYWORD_ONLY", "False", "bool"),
    ("now_iso", "KEYWORD_ONLY", "None", "str | None"),
    (
        "execution_mode",
        "KEYWORD_ONLY",
        "'auto'",
        # RUN-STREAM E1a: `"stream"` is the one additive literal (translated to `auto` at entry).
        "Literal['auto', 'stream', 'sequential', 'full_frame', 'out_of_core']",
    ),
    ("sink", "KEYWORD_ONLY", "None", "TransactionalSink | None"),
    ("source_loader", "KEYWORD_ONLY", "None", "Callable[[str], pa.Table] | None"),
    # CONFIG-EXPLICIT E2c: the loader's declared schemas, required with a loader.
    ("source_loader_schemas", "KEYWORD_ONLY", "None", "Mapping[str, pa.Schema] | None"),
    ("fpe_chunk_count", "KEYWORD_ONLY", "4", "int"),
    ("explain_plan", "KEYWORD_ONLY", "False", "bool"),
    ("auto_chunk", "KEYWORD_ONLY", "True", "bool"),
    ("chunk_size_rows", "KEYWORD_ONLY", "50000", "int"),
    ("auto_chunk_threshold_rows", "KEYWORD_ONLY", "100000", "int"),
    ("native_threads", "KEYWORD_ONLY", "None", "int | None"),
    ("out_of_core_threshold_rows", "KEYWORD_ONLY", "5000000", "int"),
    ("full_frame_reject_rows", "KEYWORD_ONLY", "7500000", "int"),
    ("out_of_core_budget_bytes", "KEYWORD_ONLY", "None", "int | None"),
    # RUN-STREAM E1b: the one additive DuckDB thread cap for the out-of-core route.
    ("out_of_core_threads", "KEYWORD_ONLY", "None", "int | None"),
    ("key_provider", "KEYWORD_ONLY", "None", "KeyProvider | None"),
    ("out_of_core_reorder_threshold_rows", "KEYWORD_ONLY", "None", "int | None"),
    ("progress", "KEYWORD_ONLY", "None", "ProgressSink | None"),
    ("quarantine_runtime", "KEYWORD_ONLY", "None", "Any"),
    ("_provider_snapshot", "KEYWORD_ONLY", "None", "Mapping[str, Callable[[Faker], Any]] | None"),
    # E1: the one additive keyword the file-access policy adds (compatibility contract section 9).
    ("file_access", "KEYWORD_ONLY", "None", "FileAccess | None"),
    # project-layout E2: the placed quarantine path; replaces quarantine.output_path after the hash.
    ("quarantine_path", "KEYWORD_ONLY", "None", "str | None"),
    # GEN-CLI E1 (#460): config-relative paths resolve against this folder (compatibility contract).
    ("base_dir", "KEYWORD_ONLY", "None", "str | Path | None"),
    # SUB-RUN E2: what a `subset:` block does; additive (compatibility contract section 4.1).
    (
        "subset_request",
        "KEYWORD_ONLY",
        "'config'",
        "SubsetRequest | Literal['config', 'skip']",
    ),
    # Additive: a plain auto run reads whole the lazy sources it cannot keep lazy.
    # RUN-STREAM E8: the mask tables a strict-stream run narrows to; additive (contract section 4.1).
    ("stream_tables", "KEYWORD_ONLY", "None", "frozenset[str] | None"),
    # PRE-FREEZE E2a/E2c: the six rollout switches live only in this experimental object.
    ("tuning", "KEYWORD_ONLY", "None", "RunTuning | None"),
)
FROZEN_RETURN = "ExecutionResult"


def _observed() -> tuple[tuple[str, str, str, str], ...]:
    rows = []
    for p in inspect.signature(run_pipeline).parameters.values():
        default = "<required>" if p.default is inspect.Parameter.empty else repr(p.default)
        annotation = "" if p.annotation is inspect.Parameter.empty else str(p.annotation)
        rows.append((p.name, p.kind.name, default, annotation))
    return tuple(rows)


def test_run_pipeline_parameters_are_frozen() -> None:
    assert _observed() == FROZEN_PARAMETERS


def test_run_pipeline_return_annotation_is_frozen() -> None:
    assert str(inspect.signature(run_pipeline).return_annotation) == FROZEN_RETURN


def test_the_frozen_table_covers_every_parameter_once() -> None:
    names = [row[0] for row in FROZEN_PARAMETERS]
    assert len(names) == len(set(names)) == 39
    positional = [r[0] for r in FROZEN_PARAMETERS if r[1] == "POSITIONAL_OR_KEYWORD"]
    assert positional == ["config", "sources"]


def test_the_public_names_are_the_same_function() -> None:
    assert decoy_engine.run_pipeline is run_pipeline
    assert execution_run_pipeline is run_pipeline


# (name, default repr, shown in repr, compared by ==): the public fields of `ExecutionResult`.
FROZEN_RESULT_FIELDS: tuple[tuple[str, str, bool, bool], ...] = (
    ("outputs", "<required>", True, True),
    ("timings", "()", True, True),
    ("boundary_conversion_ms", "0.0", True, True),
    ("warnings", "()", True, True),
    ("quality_metrics", "<factory>", True, True),
    ("table_kinds", "<factory>", True, True),
    ("row_errors", "()", True, True),
    ("quarantine_access", "None", False, True),
    ("sample_source_rows", "None", False, False),
    ("publication_receipt", "None", True, True),
    ("native_fallback_code", "None", False, False),
)


def test_execution_result_fields_are_frozen() -> None:
    import dataclasses

    from decoy_engine.execution._adapter import ExecutionResult

    observed = []
    for f in dataclasses.fields(ExecutionResult):
        if f.default is not dataclasses.MISSING:
            default = repr(f.default)
        elif f.default_factory is not dataclasses.MISSING:
            default = "<factory>"
        else:
            default = "<required>"
        observed.append((f.name, default, f.repr, f.compare))
    assert tuple(observed) == FROZEN_RESULT_FIELDS


def test_the_removed_keywords_are_not_parameters() -> None:
    """E-S1b and E-S1c (B7): no caller used these; the secret cache policy has no per-run setter."""
    names = set(inspect.signature(run_pipeline).parameters)
    removed = {"progress_interval_s", "secret_registry", "secret_cache_policy"}
    assert not names & (removed | {"stream_chunked_output"})


# The six retired keywords with the default each had, in one table for both tests below.
RETIRED_SWITCHES: tuple[tuple[str, bool], ...] = (
    ("chunked_dispatcher_enabled", True),
    ("multi_table_dispatch_enabled", True),
    ("unified_slice_enabled", True),
    ("use_byte_estimate_routing", True),
    ("use_probe_routing", True),
    ("resident_fallback", False),
)


def test_at_e2d_the_six_switch_keywords_are_not_parameters() -> None:
    """PRE-FREEZE E2c: `tuning=RunTuning(...)` is the only way to set the six rollout switches."""
    assert not set(inspect.signature(run_pipeline).parameters) & {
        name for name, _ in RETIRED_SWITCHES
    }


@pytest.mark.parametrize("isolate", [True, False], ids=["isolate", "in-process"])
@pytest.mark.parametrize(("keyword", "former_default"), RETIRED_SWITCHES)
def test_a_retired_keyword_is_a_type_error_before_any_worker_starts(
    monkeypatch: pytest.MonkeyPatch, keyword: str, former_default: bool, isolate: bool
) -> None:
    """`run_pipeline_isolated` binds forwarded keywords against the `run_pipeline` signature first."""
    from decoy_engine.execution import _isolated_run as iso

    def _no_spawn(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a worker was started for a call that cannot be valid")

    # `run_pipeline` itself stays real: its signature is what the keywords are checked against.
    monkeypatch.setattr(iso.subprocess, "Popen", _no_spawn)
    monkeypatch.setattr(iso, "_spawn_and_classify", _no_spawn)
    monkeypatch.setattr(iso, "_run_in_process", _no_spawn)
    with pytest.raises(TypeError, match=keyword):
        iso.run_pipeline_isolated(
            {"tables": []},
            None,
            engine_version="e2c-test",
            isolate=isolate,
            **{keyword: former_default},
        )
