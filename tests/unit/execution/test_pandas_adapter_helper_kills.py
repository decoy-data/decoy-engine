"""TQ mutation-kill oracles for `PandasExecutionAdapter`'s SMALL surfaces:
`__init__` (handler table), `run_single` (the single-table convenience guard).
The big `run` / `_dispatch_mask_node` / `_resolve_fk_node` / `_parent_map`
methods are graded by their own kill files. These drive the leaf surfaces
directly and assert the machine fields each owns.
"""

from __future__ import annotations

import pytest

from decoy_engine import reasons
from decoy_engine.execution import ExecutionError
from decoy_engine.execution._pandas_adapter import (
    PandasExecutionAdapter,
)
from decoy_engine.keyprovider import SecretKeyProvider
from decoy_engine.relationships._graph import OrphanPolicy
from tests.perf_fixtures.fk_relational import build_fk_relational

_SECRET = SecretKeyProvider(b"a-strong-32B+-managed-secret-value!!", key_version="v1")


class TestAdapterInit:
    def test_configured_fpe_chunk_count_reaches_the_fpe_key(self) -> None:
        # __init__ REPLACES the shared SCALAR "fpe" handler with one built at the
        # adapter's fpe_chunk_count, so the knob is live. Registering it under a
        # renamed key ("XXfpeXX" / "FPE") leaves the default-chunk-count SCALAR
        # handler under "fpe", so a non-default configured count never lands. Use
        # a non-default (9) since the default is 4 on both sides.
        adapter = PandasExecutionAdapter(fpe_chunk_count=9)
        assert adapter.supports_strategy("fpe") is True
        assert adapter._handlers["fpe"]._chunk_count == 9


class TestRunSingleTableGuard:
    def test_multi_table_plan_without_explicit_table_fails_closed(self) -> None:
        # run_single infers the table only for a single-table plan; a 2-table
        # plan with no `table=` must raise the coded error. Kills the code
        # nulled/renamed/re-cased mutants (the code is the machine field).
        fx = build_fk_relational(rows=20, width=2, orphan_frac=0.0)
        source = next(iter(fx.sources.values()))
        with pytest.raises(ExecutionError) as exc:
            PandasExecutionAdapter().run_single(
                fx.plan,
                source,
                registry=fx.registry,
                relationship_graph=fx.graph(OrphanPolicy.PRESERVE),
                namespace_registry=fx.namespace_registry,
                table=None,
            )
        assert exc.value.code == "run_single_requires_table"
        # The message is the catalog summary of the code (the old hint is not public text).
        assert exc.value.message == reasons.get("runtime", "run_single_requires_table").summary

    def test_key_provider_forwarded_to_run(self) -> None:
        # run_single forwards `key_provider` to `run`; a keyed column masks off
        # the managed secret WITH it and off job_seed WITHOUT it, so the outputs
        # differ. Kills the key_provider=None (mut_21) and dropped-kwarg (mut_28)
        # mutants -- the mask-key derivation path on this public method.
        adapter = PandasExecutionAdapter()
        # width=0: `run_single` takes no projection policy, so carry no undeclared payload columns.
        fx = build_fk_relational(rows=120, width=0, orphan_frac=0.0)
        graph = fx.graph(OrphanPolicy.PRESERVE)
        source = fx.sources["parent"]
        common = {
            "registry": fx.registry,
            "relationship_graph": graph,
            "namespace_registry": fx.namespace_registry,
            "table": "parent",
        }
        unkeyed = adapter.run_single(fx.plan, source, **common)
        keyed = adapter.run_single(fx.plan, source, key_provider=_SECRET, **common)
        assert not keyed.outputs["parent"].equals(unkeyed.outputs["parent"])
