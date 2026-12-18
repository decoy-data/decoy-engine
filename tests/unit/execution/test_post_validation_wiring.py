"""A1: wiring the post-execution scan suite into `run_pipeline`.

These cells cover the opt-in surface, the finalize seam, and the routing
interaction for the default-OFF `post_validation` runtime flag. They do NOT
re-test scan logic (the eight scans + the merge site are covered by
tests/unit/validation/ and tests/privacy/); they prove the WIRING: a real leak
reaches `failed_checks` through `run_pipeline`, the flag off is inert, an
opted-in job is never sent to a bounded route where the scans cannot run, and
the config + enforce signal reach the runner / platform consumer.

The fail-before proof is `test_post_validation_on_injected_leak_populates_
failed_checks`: the same leaky config, off (leak uncaught) then on (caught).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import ExecutionResult, run_pipeline
from decoy_engine.execution._pipeline_routing import _sequential_eligible, decide_execution_route
from decoy_engine.execution.pipeline.post_scan import _gate as post_scan_module
from decoy_engine.relationships import RelationshipGraph
from tests._declared_schema import declare_rest
from tests._routing_overrides import override_routing

_ENGINE_VERSION = "a1-post-validation-test"


def _validated(raw: dict[str, Any]) -> dict[str, Any]:
    """The run_pipeline contract: caller pre-validates, engine consumes the dump."""
    return PipelineConfig.model_validate(declare_rest(raw)).model_dump()


def _single_mask_config(
    tmp_path: Path,
    *,
    column: str,
    strategy: str,
    provider_config: dict[str, Any],
    values: list[str],
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """A validated single non-FK mask table + its resident source.

    No relationships -> routes full_frame; the unified slice declines whenever
    `post_validation` is set, so the finalize seam always runs.
    """
    src = pa.table({column: pa.array(values, type=pa.string())})
    src_path = tmp_path / f"{column}.parquet"
    pq.write_table(src, src_path)
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "path": str(src_path), "format": "parquet"}},
        "targets": {
            "t": {"type": "file", "path": str(tmp_path / "t.out.parquet"), "format": "parquet"}
        },
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": column,
                        "strategy": strategy,
                        "provider": "person_email",
                        "namespace": "ns",
                        "provider_config": provider_config,
                    }
                ],
            }
        ],
    }
    return _validated(raw), {"t": src}


def _leaky_config(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """A truncate column that leaks: "AAAAA"[:3] == "AAA", a source value.

    truncate is a substitution strategy, so a source value reappearing in the
    output is genuine leakage -> the leakage scan hard-fails. The leak is real
    on any engine (no wiring needed to produce it); only detection is wired.
    """
    return _single_mask_config(
        tmp_path,
        column="code",
        strategy="truncate",
        provider_config={"length": 3},
        values=["AAAAA", "AAA", "BBBBB"],
    )


def _clean_config(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """A truncate column whose distinct prefixes match no source value."""
    return _single_mask_config(
        tmp_path,
        column="code",
        strategy="truncate",
        provider_config={"length": 3},
        values=["AAAxx", "BBByy", "CCCzz"],
    )


def _hash_config(tmp_path: Path, values: list[str]) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    return _single_mask_config(
        tmp_path, column="email", strategy="hash", provider_config={}, values=values
    )


def _dup_pk_fk_config(
    tmp_path: Path, *, keep_keys: bool = False
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """An FK job whose declared-PK parent column truncates to a single value.

    "p{i}"[:1] == "p" for every row, so every masked PK collides -> the
    pk_uniqueness scan hard-fails. The declared PK comes from the relationship's
    `parent.columns`. This job is sequential-eligible pure-mask FK, so it also
    exercises the routing decline (post_validation forces full_frame).
    """
    n = 5
    parent = pa.table({"id": pa.array([f"p{i}" for i in range(n)], type=pa.string())})
    child = pa.table(
        {
            "id": pa.array([f"c{i}" for i in range(n)], type=pa.string()),
            "parent_id": pa.array([f"p{i}" for i in range(n)], type=pa.string()),
        }
    )
    pp = tmp_path / "parent.parquet"
    cp = tmp_path / "child.parquet"
    pq.write_table(parent, pp)
    pq.write_table(child, cp)
    trunc = {"strategy": "truncate", "provider": "person_email", "provider_config": {"length": 1}}
    if keep_keys:
        # The post-scan gate withholds a run that collapses its declared keys, so a test that
        # needs the run to complete keeps them unique.
        trunc = {"strategy": "hash", "namespace": "ns"}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            "parent": {"type": "file", "path": str(pp), "format": "parquet"},
            "child": {"type": "file", "path": str(cp), "format": "parquet"},
        },
        "targets": {
            "parent": {"type": "file", "path": str(tmp_path / "po.parquet"), "format": "parquet"},
            "child": {"type": "file", "path": str(tmp_path / "co.parquet"), "format": "parquet"},
        },
        "tables": [
            {"name": "parent", "columns": [{"name": "id", **trunc}]},
            {
                "name": "child",
                "columns": [
                    {"name": "parent_id", **trunc},
                    {"name": "id", "strategy": "passthrough"},
                ],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["parent_id"]}],
                "orphan_policy": "preserve",
                "namespace": "ns",
            }
        ],
    }
    return _validated(raw), {"parent": parent, "child": child}


def _value_reuse_and_leak_config(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """One table, two columns whose OUTPUT re-emits SOURCE values.

    `name` uses shuffle, a value-reuse strategy: its output is a permutation of the
    source, so every output value is a source value by design (the leakage scan
    treats this as legitimate, so sampled_values is the only place it could leak).
    `code` uses truncate and leaks ("AAAAA"[:3] == "AAA", a source value). Both
    prove the same point: reading sampled_values off the output alone would carry
    source PII into the manifest, so the source-equality filter must catch it.
    """
    src = pa.table(
        {
            "name": pa.array(["alice", "bob", "carol"], type=pa.string()),
            "code": pa.array(["AAAAA", "AAA", "BBBBB"], type=pa.string()),
        }
    )
    src_path = tmp_path / "t.parquet"
    pq.write_table(src, src_path)
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "path": str(src_path), "format": "parquet"}},
        "targets": {
            "t": {"type": "file", "path": str(tmp_path / "t.out.parquet"), "format": "parquet"}
        },
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "name", "strategy": "shuffle", "namespace": "ns"},
                    {
                        "name": "code",
                        "strategy": "truncate",
                        "provider": "person_email",
                        "namespace": "ns",
                        "provider_config": {"length": 3},
                    },
                ],
            }
        ],
    }
    return _validated(raw), {"t": src}


def _quarantine_config(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """A luhn-validated passthrough column with one bad row quarantined.

    "4532015112830367" fails the luhn check and is routed to quarantine, so the
    output has ONE FEWER row than the source. That row-count gap is exactly what
    made null_audit false-fail before the scanned source was aligned to the
    post-quarantine output.
    """
    src = pa.table({"cc": pa.array(["4111111111111111", "4532015112830367"], type=pa.string())})
    src_path = tmp_path / "cc.parquet"
    pq.write_table(src, src_path)
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "path": str(src_path), "format": "parquet"}},
        "targets": {
            "t": {"type": "file", "path": str(tmp_path / "t.out.parquet"), "format": "parquet"}
        },
        "tables": [{"name": "t", "columns": [{"name": "cc", "strategy": "passthrough"}]}],
        "validators": [{"name": "luhn", "columns": {"t": ["cc"]}}],
        "quarantine": {
            "enabled": True,
            "output_path": str(tmp_path / "quarantine.jsonl"),
            "triggers": ["validation_fail"],
        },
    }
    return _validated(raw), {"t": src}


def _quarantine_hides_leak_config(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """A truncate leak that a quarantined row would hide from an aligned source.

    `code` truncates to length 3: row0 "AAAAA" -> "AAA" (published), row1 "AAA" ->
    "AAA". The luhn validator on `cc` quarantines ONLY row1, so the output keeps
    row0's published "AAA" -- which equals row1's SOURCE value. Aligning the
    leakage source to the post-quarantine output drops row1, so "AAA" is no longer
    a source value there and the leak goes uncaught; the full pre-quarantine source
    still holds it. Substitution-leak membership must therefore scan the full
    source.
    """
    src = pa.table(
        {
            "code": pa.array(["AAAAA", "AAA"], type=pa.string()),
            "cc": pa.array(["4111111111111111", "4532015112830367"], type=pa.string()),
        }
    )
    src_path = tmp_path / "t.parquet"
    pq.write_table(src, src_path)
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "path": str(src_path), "format": "parquet"}},
        "targets": {
            "t": {"type": "file", "path": str(tmp_path / "t.out.parquet"), "format": "parquet"}
        },
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "code",
                        "strategy": "truncate",
                        "provider": "person_email",
                        "namespace": "ns",
                        "provider_config": {"length": 3},
                    },
                    {"name": "cc", "strategy": "passthrough"},
                ],
            }
        ],
        "validators": [{"name": "luhn", "columns": {"t": ["cc"]}}],
        "quarantine": {
            "enabled": True,
            "output_path": str(tmp_path / "quarantine.jsonl"),
            "triggers": ["validation_fail"],
        },
    }
    return _validated(raw), {"t": src}


_POST_VALIDATION_KEYS = frozenset({"quality_summary", "failed_checks", "post_validation_enforce"})


# --------------------------------------------------------------------------
# Flag off: byte-identical, inert
# --------------------------------------------------------------------------


class TestFlagOffIsInert:
    def test_post_validation_off_is_byte_identical(self, tmp_path: Path) -> None:
        cfg, src = _leaky_config(tmp_path)
        off = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION)
        on = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        # Off adds none of the post-validation keys (the regression guard: a
        # future unconditional run would trip this).
        assert not (_POST_VALIDATION_KEYS & set(off.quality_metrics))
        # Validation never mutates: the masked output is byte-identical on vs off.
        assert off.outputs["t"].equals(on.outputs["t"])


# --------------------------------------------------------------------------
# Fail-before proof + clean job
# --------------------------------------------------------------------------


class TestInjectedLeakFailBefore:
    def test_post_validation_on_injected_leak_populates_failed_checks(self, tmp_path: Path) -> None:
        cfg, src = _leaky_config(tmp_path)

        # BEFORE (flag off, the main behavior): the leak is real in the output
        # AND no failed_checks are produced -- the leak is not caught.
        off = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION)
        assert "AAA" in off.outputs["t"].column("code").to_pylist()  # the leak is present
        assert "failed_checks" not in off.quality_metrics

        # AFTER (flag on): the leakage scan catches it.
        on = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        assert on.quality_metrics["quality_summary"]["failed_checks"] == ("leakage",)
        assert [c["code"] for c in on.quality_metrics["failed_checks"]] == ["leakage"]

    def test_post_validation_on_clean_job_succeeds_with_summary(self, tmp_path: Path) -> None:
        cfg, src = _clean_config(tmp_path)
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        assert "quality_summary" in r.quality_metrics
        assert r.quality_metrics["quality_summary"]["failed_checks"] == ()
        assert r.quality_metrics["failed_checks"] == []
        assert r.quality_metrics["post_validation_enforce"] is False

    def test_post_validation_on_duplicate_pk_populates_failed_checks(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The key is declared on a relationship, and a declared relationship puts the run under
        # the post-scan gate, which withholds a run that collapses its keys before post_validation
        # can report it. This test is about post_validation, so the gate is off for it; the gate's
        # own duplicate-key block is pinned in tests/unit/execution/post_scan/test_wiring.py.
        monkeypatch.setattr(post_scan_module, "post_scan_gate_applies", lambda config: False)
        cfg, src = _dup_pk_fk_config(tmp_path)
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        assert r.quality_metrics["quality_summary"]["failed_checks"] == ("pk_uniqueness",)
        assert [c["code"] for c in r.quality_metrics["failed_checks"]] == ["pk_uniqueness"]


# --------------------------------------------------------------------------
# Warn-only default vs enforce signal
# --------------------------------------------------------------------------


class TestWarnOnlyAndEnforce:
    def test_injected_leak_warn_only_does_not_fail_job(self, tmp_path: Path) -> None:
        cfg, src = _leaky_config(tmp_path)
        # The engine never fails the job on a hard-fail scan: run_pipeline
        # returns normally with the finding recorded and enforce off.
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        assert isinstance(r, ExecutionResult)
        assert [c["code"] for c in r.quality_metrics["failed_checks"]] == ["leakage"]
        assert r.quality_metrics["post_validation_enforce"] is False

    def test_injected_leak_enforce_emits_job_failure_signal(self, tmp_path: Path) -> None:
        # The plan's `test_injected_leak_enforce_fails_job`: the node-run failure
        # is the platform companion change (decoy-platform), which branches on
        # the enforce signal the engine emits. The engine itself still returns.
        cfg, src = _leaky_config(tmp_path)
        r = run_pipeline(
            cfg,
            sources=src,
            engine_version=_ENGINE_VERSION,
            post_validation=True,
            post_validation_enforce=True,
        )
        assert r.quality_metrics["post_validation_enforce"] is True
        assert r.quality_metrics["failed_checks"]  # non-empty -> platform fails the node run


# --------------------------------------------------------------------------
# Routing interaction: never silently out-of-core
# --------------------------------------------------------------------------


class _FakeProfile:
    def __init__(self, relationships: tuple[Any, ...]) -> None:
        self.relationships = relationships


class TestRoutingDeclinesBoundedRoutes:
    def test_sequential_eligible_declines_on_post_validation(self) -> None:
        eligible, reason = _sequential_eligible(
            _FakeProfile((object(),)),
            has_generate_table=False,
            fidelity_report=False,
            vault_writer=None,
            post_validation=True,
        )
        assert (eligible, reason) == (False, "post_validation_requested")

    def test_decide_route_flips_out_of_core_to_full_frame(self) -> None:
        # A large, OOC-eligible pure-mask FK job: out_of_core without the flag,
        # full_frame with it -- the job is NEVER sent to the bounded route where
        # the scans cannot run. Row-count mode (byte estimate off) isolates the
        # decline predicate. 5M < the 7.5M full-frame reject default, so the
        # declined job runs full_frame rather than fail-closed rejecting.
        common: dict[str, Any] = dict(
            has_generate_table=False,
            has_mask_table=True,
            fidelity_report=False,
            vault_writer=None,
            execution_mode="auto",
            graph=RelationshipGraph(edges=(), ordering=()),
            out_of_core_compatible=True,
            largest_table_rows=5_000_000,
            out_of_core_threshold_rows=5_000_000,
            full_frame_reject_rows=7_500_000,
            use_byte_estimate_routing=False,
            use_probe_routing=False,
        )
        profile = _FakeProfile((object(),))
        route_off, _ = decide_execution_route(profile, post_validation=False, **common)
        route_on, reason_on = decide_execution_route(profile, post_validation=True, **common)
        assert route_off == "out_of_core"
        assert route_on == "full_frame"
        assert reason_on == "post_validation_requested"

    def test_forced_sequential_with_post_validation_fails_closed(self, tmp_path: Path) -> None:
        # An operator cannot force a job onto the sequential route (where the
        # scans cannot run) while asking for post_validation: fail closed rather
        # than silently skip the suite. Mirrors fidelity_report's forced-route
        # contract.
        from decoy_engine.errors import ConfigError

        cfg, src = _dup_pk_fk_config(tmp_path)
        with pytest.raises(ConfigError, match="post_validation_requested"):
            run_pipeline(
                cfg,
                sources=src,
                engine_version=_ENGINE_VERSION,
                execution_mode="sequential",
                post_validation=True,
            )

    def test_run_pipeline_fk_job_runs_full_frame_and_reaches_seam(self, tmp_path: Path) -> None:
        # End-to-end: an FK job under post_validation runs full_frame (never a
        # bounded route) and the finalize seam produces the summary.
        cfg, src = _dup_pk_fk_config(tmp_path, keep_keys=True)
        on = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        assert on.quality_metrics["execution"]["execution_mode"] == "full_frame"
        assert "quality_summary" in on.quality_metrics

    def test_post_validation_off_at_finalize_seam_is_inert(self, tmp_path: Path) -> None:
        # Flag-off inertness must hold AT the finalize seam, not only on the
        # unified-slice path the single-table off test exercises. An FK job
        # reaches full_frame finalize, so with the flag off none of the
        # post-validation keys may appear -- this guards the "a future
        # unconditional run trips this" invariant at the seam itself. A bounded-eligible
        # job no longer reaches that seam on its own, so the route is forced.
        cfg, src = _dup_pk_fk_config(tmp_path, keep_keys=True)
        off = run_pipeline(
            cfg, sources=src, engine_version=_ENGINE_VERSION, execution_mode="full_frame"
        )
        assert off.quality_metrics["execution"]["execution_mode"] == "full_frame"
        for key in ("quality_summary", "failed_checks", "post_validation_enforce"):
            assert key not in off.quality_metrics

    def test_forced_out_of_core_with_post_validation_fails_closed(self, tmp_path: Path) -> None:
        # Symmetric to the forced-sequential case: an operator cannot force a job
        # onto the out-of-core route (where the scans cannot run) while asking
        # for post_validation -- fail closed rather than silently skip the suite.
        from decoy_engine.errors import ConfigError

        cfg, src = _dup_pk_fk_config(tmp_path)
        with pytest.raises(ConfigError, match="post_validation_requested"):
            run_pipeline(
                cfg,
                sources=src,
                engine_version=_ENGINE_VERSION,
                execution_mode="out_of_core",
                post_validation=True,
            )


# --------------------------------------------------------------------------
# Config round-trip + privacy + combined flags
# --------------------------------------------------------------------------


class TestConfigRoundTripPrivacyCombined:
    def test_config_round_trips_post_validation_flags(self, tmp_path: Path) -> None:
        # post_validation_skip and post_validation_sample_size must reach the
        # runner. Skip 'leakage' on a leaky job -> no leakage failure, but the
        # rest of the suite still runs (the column is still sampled).
        cfg, src = _leaky_config(tmp_path)
        skipped = run_pipeline(
            cfg,
            sources=src,
            engine_version=_ENGINE_VERSION,
            post_validation=True,
            post_validation_skip=["leakage"],
        )
        summary = skipped.quality_metrics["quality_summary"]
        assert "leakage" not in summary["failed_checks"]
        # The rest of the suite still ran: the sampled_values scan sampled the truncate column and
        # the filter withheld its text samples (truncate is not a fresh-text strategy).
        assert any(w["code"] == "sampled_values_withheld" for w in summary["quality_warnings"])

        # sample_size caps the per-column evidence.
        hcfg, hsrc = _hash_config(tmp_path, [f"u{i}@x.com" for i in range(10)])
        capped = run_pipeline(
            hcfg,
            sources=hsrc,
            engine_version=_ENGINE_VERSION,
            post_validation=True,
            post_validation_sample_size=2,
        )
        sampled = capped.quality_metrics["quality_summary"]["sampled_values"]
        assert all(len(v) == 2 for v in sampled.values())

    def test_summary_contains_no_source_pii(self, tmp_path: Path) -> None:
        # Hash (substitution) output is synthetic, so no filtering is needed here;
        # this is the original case, kept as the baseline. The value-reuse / leak
        # case below is the one it missed.
        source_values = ["a@x.com", "b@x.com", "c@x.com"]
        cfg, src = _hash_config(tmp_path, source_values)
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        sampled = r.quality_metrics["quality_summary"]["sampled_values"]
        emitted = {v for values in sampled.values() for v in values}
        assert emitted  # synthetic spot-check rows were captured
        assert not (emitted & set(source_values)), "a source value leaked into the summary"

    def test_summary_no_source_pii_for_value_reuse_and_leak(self, tmp_path: Path) -> None:
        # The gap the hash-only case missed: a shuffle column re-emits source
        # values by design and a leaking truncate echoes one by accident, so
        # reading sampled_values off the output alone would carry source PII into
        # the manifest. The source-equality filter must keep every source value
        # out. Fails on the pre-fix wiring (which forwarded the runner verbatim).
        cfg, src = _value_reuse_and_leak_config(tmp_path)
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        sampled = r.quality_metrics["quality_summary"]["sampled_values"]
        source_values = set(src["t"].column("name").to_pylist()) | set(
            src["t"].column("code").to_pylist()
        )
        emitted = {v for values in sampled.values() for v in values}
        assert not (emitted & source_values), "a source value reached sampled_values"
        # The shuffle column is entirely source-equal -> its entry is dropped
        # (no synthetic evidence to show), rather than surfacing an empty list.
        assert "t.name" not in sampled
        # truncate is not a fresh-text strategy, so its text samples are withheld outright.
        assert "t.code" not in sampled
        notes = r.quality_metrics["quality_summary"]["quality_warnings"]
        assert any(w["code"] == "sampled_values_withheld" for w in notes)

    def test_fidelity_and_post_validation_both_on(self, tmp_path: Path) -> None:
        # Both are full-frame-forcing report attachments; both must appear.
        cfg, src = _hash_config(tmp_path, ["a@x.com", "b@x.com", "c@x.com"])
        r = run_pipeline(
            cfg,
            sources=src,
            engine_version=_ENGINE_VERSION,
            fidelity_report=True,
            post_validation=True,
        )
        assert "fidelity_reports" in r.quality_metrics
        assert "quality_summary" in r.quality_metrics
        assert r.quality_metrics["execution"]["execution_mode"] == "full_frame"


# --------------------------------------------------------------------------
# Quarantine alignment: a successful quarantine is not a false null_audit fail
# --------------------------------------------------------------------------


class TestQuarantineAlignment:
    def test_quarantine_does_not_false_fail_null_audit(self, tmp_path: Path) -> None:
        # A quarantined row leaves the output with fewer rows than the source.
        # The scans must run against the row-aligned source, so a successful
        # quarantine does NOT read as a null_audit (row-count) hard failure.
        # Fails on the pre-fix wiring (scanned the unfiltered source).
        cfg, src = _quarantine_config(tmp_path)
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        # The bad row was quarantined: output has one fewer row than the source.
        assert r.quality_metrics["quarantine"]["total_quarantined"] == 1
        assert r.outputs["t"].num_rows == 1
        assert src["t"].num_rows == 2
        # The successful quarantine is not a false hard failure.
        assert "null_audit" not in r.quality_metrics["quality_summary"]["failed_checks"]
        assert not any(c["code"] == "null_audit" for c in r.quality_metrics["failed_checks"])

    def test_quarantine_does_not_hide_substitution_leak(self, tmp_path: Path) -> None:
        # The mirror of the null_audit case: a POSITIONAL scan wants the aligned
        # source, but the leakage MEMBERSHIP scan must keep the full pre-quarantine
        # source. Quarantining row1 (source code "AAA") leaves row0's published
        # "AAA" -- a real source value -- in the output; the aligned source no
        # longer contains "AAA", so scanning it would miss the leak. Fails on the
        # pre-fix wiring, which aligned the source for every scan.
        cfg, src = _quarantine_hides_leak_config(tmp_path)
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        # The bad row was quarantined: output has one fewer row than the source.
        assert r.quality_metrics["quarantine"]["total_quarantined"] == 1
        assert r.outputs["t"].num_rows == 1
        assert "AAA" in r.outputs["t"].column("code").to_pylist()  # the leak survived quarantine
        # The leak IS caught despite the quarantine (full-source membership scan).
        assert "leakage" in r.quality_metrics["quality_summary"]["failed_checks"]
        assert any(c["code"] == "leakage" for c in r.quality_metrics["failed_checks"])
        # The positional scan is still not a false failure (aligned source).
        assert "null_audit" not in r.quality_metrics["quality_summary"]["failed_checks"]


# --------------------------------------------------------------------------
# Dotted-name key collision: the source-equality filter is injective
# --------------------------------------------------------------------------


class TestDottedNameCollision:
    def test_dotted_name_collision_strips_source_value(self) -> None:
        # table "a" / column "b.c" and table "a.b" / column "c" both flatten to the
        # same "a.b.c" key. "AAA" is a real source value of a."b.c"; a filter that
        # keyed by the flattened string alone would compare the sample against
        # whichever colliding column iterated LAST (here a.b."c" = {"XXX"}) and let
        # "AAA" survive. The union-over-collisions fix strips it regardless of the
        # `sources` insertion order.
        from types import SimpleNamespace

        from decoy_engine.plan._types import SeedEnvelope, TableSeed
        from decoy_engine.validation.post._sample_filter import filter_samples
        from tests.unit.validation.test_sample_filter import _seed

        sources = {
            "a": pa.table({"b.c": pa.array(["AAA"], type=pa.string())}),
            "a.b": pa.table({"c": pa.array(["XXX"], type=pa.string())}),
        }
        plan = SimpleNamespace(
            seed_envelope=SeedEnvelope(
                job_seed=b"\x00" * 8,
                per_table=(
                    ("a", TableSeed(per_column=(("b.c", _seed("faker")),), per_group=())),
                    ("a.b", TableSeed(per_column=(("c", _seed("faker")),), per_group=())),
                ),
            )
        )
        kept, _ = filter_samples(
            {"a.b.c": ["AAA", "SYNTH"]}, plan=plan, outputs=sources, sources=sources
        )
        assert kept["a.b.c"] == ["SYNTH"]  # the source value is stripped despite the collision

    def test_an_undeclared_colliding_source_column_still_strips_its_value(self) -> None:
        # Only a."b.c" is masked. The undeclared a.b."c" flattens to the same key and holds
        # "XXX", a source value that must not reach the samples either.
        from types import SimpleNamespace

        from decoy_engine.plan._types import SeedEnvelope, TableSeed
        from decoy_engine.validation.post._sample_filter import filter_samples
        from tests.unit.validation.test_sample_filter import _seed

        sources = {
            "a": pa.table({"b.c": pa.array(["AAA"], type=pa.string())}),
            "a.b": pa.table({"c": pa.array(["XXX"], type=pa.string())}),
        }
        plan = SimpleNamespace(
            seed_envelope=SeedEnvelope(
                job_seed=b"\x00" * 8,
                per_table=(("a", TableSeed(per_column=(("b.c", _seed("faker")),), per_group=())),),
            )
        )
        kept, _ = filter_samples(
            {"a.b.c": ["XXX", "SYNTH"]}, plan=plan, outputs=sources, sources=sources
        )
        assert kept["a.b.c"] == ["SYNTH"]

    def test_a_dictionary_encoded_colliding_source_column_still_strips_its_value(self) -> None:
        # The undeclared a.b."c" is dictionary-encoded. Its values are decoded and stripped too.
        from types import SimpleNamespace

        from decoy_engine.plan._types import SeedEnvelope, TableSeed
        from decoy_engine.validation.post._sample_filter import filter_samples
        from tests.unit.validation.test_sample_filter import _seed

        sources = {
            "a": pa.table({"b.c": pa.array(["AAA"], type=pa.string())}),
            "a.b": pa.table({"c": pa.array(["XXX"], type=pa.string()).dictionary_encode()}),
        }
        plan = SimpleNamespace(
            seed_envelope=SeedEnvelope(
                job_seed=b"\x00" * 8,
                per_table=(("a", TableSeed(per_column=(("b.c", _seed("faker")),), per_group=())),),
            )
        )
        kept, _ = filter_samples(
            {"a.b.c": ["XXX", "SYNTH"]}, plan=plan, outputs=sources, sources=sources
        )
        assert kept["a.b.c"] == ["SYNTH"]

    def test_a_nested_colliding_source_column_withholds_the_samples(self) -> None:
        # A colliding source column the filter cannot read withholds the key, never passes it.
        from types import SimpleNamespace

        from decoy_engine.plan._types import SeedEnvelope, TableSeed
        from decoy_engine.validation.post._sample_filter import filter_samples
        from tests.unit.validation.test_sample_filter import _seed

        sources = {
            "a": pa.table({"b.c": pa.array(["AAA"], type=pa.string())}),
            "a.b": pa.table({"c": pa.array([["XXX"]], type=pa.list_(pa.string()))}),
        }
        plan = SimpleNamespace(
            seed_envelope=SeedEnvelope(
                job_seed=b"\x00" * 8,
                per_table=(("a", TableSeed(per_column=(("b.c", _seed("faker")),), per_group=())),),
            )
        )
        kept, notes = filter_samples(
            {"a.b.c": ["XXX", "SYNTH"]}, plan=plan, outputs=sources, sources=sources
        )
        assert "a.b.c" not in kept
        assert [n.detail["reason"] for n in notes] == ["not_hashable"]


# --------------------------------------------------------------------------
# Loader-backed job forced to full_frame: real outputs, not silent empties
# --------------------------------------------------------------------------


class TestLoaderBackedFullFrame:
    @override_routing(byte_estimate=False)
    def test_source_loader_fk_job_post_validation_produces_real_outputs(
        self, tmp_path: Path
    ) -> None:
        # A relationship job supplied via `source_loader` with an EMPTY `sources`
        # dict: sequential / out-of-core would read one table at a time through the
        # loader, but post_validation declines those routes and forces full_frame.
        # The full_frame continuation must MATERIALIZE the loader-backed tables, not
        # emit empty outputs with an empty summary. Fails on the pre-fix wiring,
        # which materialized only the (empty) caller_sources.
        cfg, src = _dup_pk_fk_config(tmp_path)

        def loader(name: str) -> pa.Table:
            return src[name]

        r = run_pipeline(
            cfg,
            sources={},  # lazy path: nothing resident up front
            engine_version=_ENGINE_VERSION,
            source_loader=loader,
            source_loader_schemas={n: t.schema for n, t in src.items()},
            post_validation=True,
            # rollback path: row-count routing
        )
        # Declined the bounded route -> full_frame, but with the REAL tables.
        assert r.quality_metrics["execution"]["execution_mode"] == "full_frame"
        assert set(r.outputs) >= {"parent", "child"}
        assert r.outputs["parent"].num_rows == 5
        assert r.outputs["child"].num_rows == 5
        # A real validation summary over real data: the truncated PK collides, so
        # pk_uniqueness hard-fails. Empty outputs would leave failed_checks empty.
        assert r.quality_metrics["quality_summary"]["failed_checks"] == ("pk_uniqueness",)
        assert [c["code"] for c in r.quality_metrics["failed_checks"]] == ["pk_uniqueness"]


class TestChunkAndSplitDeclineForPostValidation:
    def test_explain_plan_keeps_its_decision_and_names_the_post_validation_reason(
        self, tmp_path: Path
    ) -> None:
        cfg, src = _hash_config(tmp_path, [f"u{i}@x.com" for i in range(20)])
        r = run_pipeline(
            cfg,
            sources=src,
            engine_version=_ENGINE_VERSION,
            post_validation=True,
            explain_plan=True,
            auto_chunk_threshold_rows=1,
        )
        assert r.quality_metrics["execution"]["execution_mode"] == "full_frame"
        plan = r.quality_metrics["execution_plan"]
        assert plan["chunk_class_reason"] == "post_validation_requested"
        assert plan["rejections"]["chunked"] == "post_validation_requested"
        # The routes the planner judged keep their own reasons.
        assert plan["rejections"]["sequential_relationship"]
        assert plan["rejections"]["out_of_core_relationship"]
        assert "declared_route_refusals" not in r.quality_metrics["execution"]

    def test_multi_table_split_declines_without_a_refusal_ledger_entry(self) -> None:
        from decoy_engine.declared_casting._refusals import collect_refusals, refusal_for
        from decoy_engine.execution._pipeline_multi_table import decide_multi_table_split

        with collect_refusals():
            split = decide_multi_table_split(
                {},
                plan=None,  # type: ignore[arg-type]
                registry=None,  # type: ignore[arg-type]
                graph=None,  # type: ignore[arg-type]
                substrate="pandas",
                caller_sources={},
                table_kinds={},
                auto_chunk=True,
                auto_chunk_threshold_rows=1,
                dispatcher_enabled=True,
                split_enabled=True,
                vault_writer_present=False,
                post_validation=True,
            )
            assert refusal_for("multi_table_split") is None
        assert split is None

    def test_clean_faker_job_over_the_chunk_threshold_runs_full_frame_and_passes(
        self, tmp_path: Path
    ) -> None:
        cfg, src = _single_mask_config(
            tmp_path,
            column="email",
            strategy="faker",
            provider_config={},
            values=[f"user{i}@x.com" for i in range(20)],
        )
        r = run_pipeline(
            cfg,
            sources=src,
            engine_version=_ENGINE_VERSION,
            post_validation=True,
            auto_chunk_threshold_rows=1,
        )
        assert "leakage" not in r.quality_metrics["quality_summary"]["failed_checks"]
        assert r.quality_metrics["execution"]["execution_mode"] == "full_frame"
        assert r.quality_metrics["auto_chunk"]["reason"] == "post_validation_requested"
        assert "declared_route_refusals" not in r.quality_metrics["execution"]

    def test_plain_post_validation_job_has_no_declared_route_refusals(self, tmp_path: Path) -> None:
        cfg, src = _hash_config(tmp_path, ["a@x.com", "b@x.com", "c@x.com"])
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        assert "declared_route_refusals" not in r.quality_metrics["execution"]


# --------------------------------------------------------------------------
# MASK-VALUE-KEYED S2: the unique and match verdicts read delivered pairs only
# --------------------------------------------------------------------------

_SET_MODES = ["unique", "match_source_cardinality"]


@pytest.fixture
def verdicts(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every `mode_verdict` result of the run, so a test can tell an evaluated verdict from a skip."""
    from decoy_engine.validation.post._checks import _cardinality

    seen: list[Any] = []
    real = _cardinality.mode_verdict

    def spy(*args: Any) -> Any:
        verdict = real(*args)
        seen.append(tuple(verdict))
        return verdict

    monkeypatch.setattr(_cardinality, "mode_verdict", spy)
    return seen


def _warning_codes(result: ExecutionResult) -> list[str]:
    warns = result.quality_metrics["quality_summary"]["quality_warnings"]
    return [w["code"] if isinstance(w, dict) else w.code for w in warns]


def _set_level_job(
    tmp_path: Path,
    mode: str,
    *,
    names: list[str],
    extra: dict[str, list[Any]] | None = None,
    columns: list[dict[str, Any]] | None = None,
    **top: Any,
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """One table with a scalar faker `name` in `mode` (pool of 50, so capacity is never the issue)."""
    data: dict[str, Any] = {"name": pa.array(names, type=pa.string())}
    for col, values in (extra or {}).items():
        data[col] = pa.array(values, type=pa.string())
    src = pa.table(data)
    path = tmp_path / "t.parquet"
    pq.write_table(src, path)
    faker = {
        "name": "name",
        "strategy": "faker",
        "provider": "person_first_name",
        "namespace": "ns",
        "pool_size": 50,
        "cardinality_mode": mode,
    }
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "path": str(path), "format": "parquet"}},
        "targets": {
            "t": {"type": "file", "path": str(tmp_path / "o.parquet"), "format": "parquet"}
        },
        "tables": [{"name": "t", "columns": [faker, *(columns or [])]}],
        **top,
    }
    return _validated(raw), {"t": src}


def _later_writer(tmp_path: Path, delivered: str | None) -> list[dict[str, Any]]:
    """A joint_mask after the faker that rewrites `name` from a one-row reference table."""
    ref = tmp_path / "ref.parquet"
    pq.write_table(
        pa.table({"id": pa.array([1], pa.int64()), "extra": ["R"], "name": [delivered]}), ref
    )
    joint = {
        "name": "extra",
        "strategy": "joint_mask",
        "provider_config": {
            "key_by": "k",
            "columns": ["extra", "name"],
            "reference": f"customer:{ref}",
        },
    }
    return [{"name": "k", "strategy": "passthrough"}, joint]


class TestKeyedModeVerdicts:
    @pytest.mark.parametrize("mode", _SET_MODES)
    def test_a_quarantined_row_leaves_a_one_to_one_delivery_evaluated(
        self, tmp_path: Path, mode: str, verdicts: list[Any]
    ) -> None:
        # Two distinct sources, a sibling validator quarantines the first row. The scan counts the
        # surviving row only: one source, one output, one pair, no null.
        cfg, src = _set_level_job(
            tmp_path,
            mode,
            names=["alice", "bob"],
            extra={"cc": ["4532015112830367", "4111111111111111"]},
            columns=[{"name": "cc", "strategy": "passthrough"}],
            validators=[{"name": "luhn", "columns": {"t": ["cc"]}}],
            quarantine={
                "enabled": True,
                "output_path": str(tmp_path / "q.jsonl"),
                "triggers": ["validation_fail"],
            },
        )
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        assert r.quality_metrics["quarantine"]["total_quarantined"] == 1
        assert r.outputs["t"].num_rows == 1
        assert r.quality_metrics["quality_summary"]["failed_checks"] == ()
        assert verdicts == [(1, 1, 1, 0)]
        codes = _warning_codes(r)
        assert "cardinality_not_checked" not in codes
        assert "cardinality_match_deviation" not in codes

    @pytest.mark.parametrize("mode", _SET_MODES)
    def test_a_second_writer_that_merges_two_outputs_is_caught(
        self, tmp_path: Path, mode: str, verdicts: list[Any]
    ) -> None:
        # Two distinct sources both survive and a second writer of the same column (a joint_mask)
        # leaves one value in both rows, so the faker delivers one output for two sources.
        # unique fails the job with counts (2, 1, 2, 0), and match gives its warning.
        extra_cols = _later_writer(tmp_path, "SAME")
        cfg, src = _set_level_job(
            tmp_path,
            mode,
            names=["alice", "bob"],
            extra={"k": ["k1", "k2"], "extra": ["x1", "x2"]},
            columns=extra_cols,
        )
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        delivered = r.outputs["t"].column("name").to_pylist()
        assert len(delivered) == 2 and len(set(delivered)) == 1
        assert verdicts == [(2, 1, 2, 0)]
        failed = r.quality_metrics["quality_summary"]["failed_checks"]
        if mode == "unique":
            assert "cardinality" in failed
        else:
            assert "cardinality" not in failed
            assert "cardinality_match_deviation" in _warning_codes(r)

    @pytest.mark.parametrize("mode", _SET_MODES)
    def test_a_second_writer_that_nulls_the_column_is_caught(
        self, tmp_path: Path, mode: str, verdicts: list[Any]
    ) -> None:
        extra_cols = _later_writer(tmp_path, None)
        cfg, src = _set_level_job(
            tmp_path,
            mode,
            names=["alice", "bob"],
            extra={"k": ["k1", "k2"], "extra": ["x1", "x2"]},
            columns=extra_cols,
        )
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        assert r.outputs["t"].column("name").to_pylist() == [None, None]
        assert verdicts == [(2, 0, 2, 2)]
        failed = r.quality_metrics["quality_summary"]["failed_checks"]
        assert ("cardinality" in failed) == (mode == "unique")

    @pytest.mark.parametrize("mode", _SET_MODES)
    def test_a_when_gated_rule_is_reported_not_checked_and_the_job_passes(
        self, tmp_path: Path, mode: str, verdicts: list[Any]
    ) -> None:
        # The rule masks only the gated rows. The passthrough rows repeat one value, so a verdict
        # over every row would count that repeat. The column gets the not-checked warning instead.
        cfg, src = _set_level_job(
            tmp_path,
            mode,
            names=["alice", "bob", "dup", "dup"],
            extra={"gate": ["x", "x", "y", "y"]},
            columns=[{"name": "gate", "strategy": "passthrough"}],
        )
        cfg["tables"][0]["columns"][0]["when"] = "gate == 'x'"
        r = run_pipeline(cfg, sources=src, engine_version=_ENGINE_VERSION, post_validation=True)
        assert r.outputs["t"].column("name").to_pylist()[2:] == ["dup", "dup"]
        assert verdicts == []
        assert "cardinality_not_checked" in _warning_codes(r)
        # The untouched rows keep their source value, which the leakage scan reports on its own.
        assert "cardinality" not in r.quality_metrics["quality_summary"]["failed_checks"]

    def test_a_nested_unique_child_gets_no_mode_verdict_and_equal_documents_pass(
        self, tmp_path: Path, verdicts: list[Any]
    ) -> None:
        doc = '{"items": [{"n": "a1"}, {"n": "b2"}], "keep": "K"}'
        src = pa.table({"payload": pa.array([doc, doc], type=pa.string())})
        path = tmp_path / "t.parquet"
        pq.write_table(src, path)
        rule = {"target": "$.items[*].n", "strategy": "faker"}
        raw = {
            "version": 2,
            "global_settings": {"seed": 7},
            "sources": {"t": {"type": "file", "path": str(path), "format": "parquet"}},
            "targets": {
                "t": {"type": "file", "path": str(tmp_path / "o.parquet"), "format": "parquet"}
            },
            "tables": [
                {
                    "name": "t",
                    "columns": [
                        {
                            "name": "payload",
                            "strategy": "nested",
                            "namespace": "payload",
                            "provider": "person_first_name",
                            "cardinality_mode": "unique",
                            "pool_size": 50,
                            "provider_config": {"rules": [rule]},
                        }
                    ],
                }
            ],
        }
        r = run_pipeline(
            _validated(raw),
            sources={"t": src},
            engine_version=_ENGINE_VERSION,
            post_validation=True,
        )
        assert verdicts == []
        assert r.quality_metrics["quality_summary"]["failed_checks"] == ()
        cells = r.outputs["t"].column("payload").to_pylist()
        assert cells[0] == cells[1]
