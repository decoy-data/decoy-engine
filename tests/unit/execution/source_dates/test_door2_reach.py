"""AT-M4 (Door 2 rows) and AT-M5: the ingest guard judges raw Arrow input on the direct entries.

`PandasExecutionAdapter.run`, `run_single`, `run_sequential` and `run_fk_out_of_core` skip Door 1,
so the source date check at Door 2 is the only one they pass. Two fixtures under `date_shift` on
`c`: Z, a zone conflict (refused at the schema), and F12, a `date64` at 1 ms (a cell rule). Each
is refused before any pandas conversion; the clean table is the control that proves the spy live.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import decoy_engine.execution._pandas_adapter as pandas_adapter
import decoy_engine.execution._sequential as sequential
from decoy_engine import reasons
from decoy_engine.execution import PandasExecutionAdapter
from decoy_engine.execution._chunked_input import INPUT_BUFFER_BYTES
from decoy_engine.execution._guards import check_ingest_dates
from decoy_engine.execution.out_of_core import run_fk_out_of_core
from decoy_engine.execution.pipeline._routing_facts import build_routing_facts
from decoy_engine.io import SourceDateTypeUnsupportedError
from decoy_engine.io.source_dates import date_scan_fields
from decoy_engine.profile._readers import LazySource
from decoy_engine.providers_v2 import get_default_registry
from tests._declared_schema import declare_rest
from tests.native._chunked_entry_support import ENGINE_VERSION, hash_col, key_provider, make_config
from tests.unit.execution.source_dates._support import TABLE, clean, config, expected_text, fixture

REGISTRY = get_default_registry()
TIME_OF_DAY = (
    "[source_date_type_unsupported] Table 't' column 'c'. "
    "A date strategy reads this column, and it holds a time of day. "
    "Cast it to a plain date32 or timestamp column."
)


def f12(rows: int = 2) -> pa.Table:
    """`date64` ticks 0 and 1 ms: the second is a time of day."""
    ticks = pa.array(list(range(rows)), pa.int64()).cast(pa.date64())
    return pa.table({"id": pa.array(range(rows), pa.int64()), "c": ticks})


CASES: dict[str, tuple[Callable[[], pa.Table], str, str]] = {
    "Z": (lambda: fixture("Z"), expected_text("Z"), "pandas_metadata"),
    "F12": (f12, TIME_OF_DAY, "date64_time_of_day"),
}


class Facts:
    """The plan and graph the run compiles for the clean table, reused for a bad one."""

    def __init__(self) -> None:
        cfg = config()
        declare_rest(cfg, {TABLE: clean()})
        self.config = cfg
        self.facts = build_routing_facts(
            cfg,
            {TABLE: clean()},
            registry=REGISTRY,
            source_loader_schemas=None,
            engine_version=ENGINE_VERSION,
            base_dir=None,
            instance_default_locale=None,
        )

    @property
    def kwargs(self) -> dict[str, Any]:
        return {
            "registry": REGISTRY,
            "relationship_graph": self.facts.graph,
            "namespace_registry": self.facts.namespace_registry,
        }


@pytest.fixture(scope="module")
def facts() -> Facts:
    return Facts()


class Spy:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, owner: Any, name: str) -> None:
        self.calls = 0
        original = getattr(owner, name)

        def counted(*args: Any, **kwargs: Any) -> Any:
            self.calls += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, counted)


def _assert_refused(exc: BaseException, text: str, kind: str) -> None:
    assert isinstance(exc, SourceDateTypeUnsupportedError)
    assert (exc.table, exc.kind, str(exc)) == (TABLE, kind, text)
    assert exc.code == reasons.runtime.SOURCE_DATE_TYPE_UNSUPPORTED
    assert exc.__cause__ is None and exc.__context__ is None


def _run(f: Facts, table: pa.Table) -> Any:
    return PandasExecutionAdapter().run(
        f.facts.plan, {TABLE: table}, key_provider=key_provider(), **f.kwargs
    )


def _run_single(f: Facts, table: pa.Table) -> Any:
    return PandasExecutionAdapter().run_single(
        f.facts.plan, table, key_provider=key_provider(), **f.kwargs
    )


def _run_sequential(f: Facts, table: pa.Table) -> Any:
    return PandasExecutionAdapter().run_sequential(
        f.facts.plan, lambda _t: table, config=f.config, key_provider=key_provider(), **f.kwargs
    )


ENTRIES: dict[str, Callable[[Facts, pa.Table], Any]] = {
    "run": _run,
    "run_single": _run_single,
    "run_sequential": _run_sequential,
}


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("case", CASES)
def test_a_direct_entry_refuses_before_any_conversion(
    entry: str, case: str, facts: Facts, monkeypatch: pytest.MonkeyPatch
) -> None:
    build, text, kind = CASES[case]
    spies = [
        Spy(monkeypatch, pandas_adapter, "to_pandas_fk_safe"),
        Spy(monkeypatch, sequential, "to_pandas_fk_safe"),
    ]
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        ENTRIES[entry](facts, build())
    _assert_refused(caught.value, text, kind)
    assert [s.calls for s in spies] == [0, 0]


@pytest.mark.parametrize("entry", ["run", "run_single", "run_sequential"])
def test_the_conversion_spy_is_live_on_the_clean_control(
    entry: str, facts: Facts, monkeypatch: pytest.MonkeyPatch
) -> None:
    spies = [
        Spy(monkeypatch, pandas_adapter, "to_pandas_fk_safe"),
        Spy(monkeypatch, sequential, "to_pandas_fk_safe"),
    ]
    ENTRIES[entry](facts, clean())
    assert sum(s.calls for s in spies) >= 1


class FkFacts:
    """A parent and a child under an FK edge, as the out-of-core runner needs. `bucket_perturb`
    is the date strategy that runner supports."""

    def __init__(self) -> None:
        parent = {"name": "parent", "columns": [{**hash_col("id", "ns_k"), "dtype": "string"}]}
        cfg = make_config(
            [
                {**hash_col("k", "ns_k"), "dtype": "string"},
                {
                    "name": "c",
                    "strategy": "bucket_perturb",
                    "namespace": "ns",
                    "provider_config": {"bucket": "month", "date_format": "%Y-%m-%d"},
                },
            ],
            extra_tables=[parent],
            relationships=[
                {
                    "parent": {"table": "parent", "columns": ["id"]},
                    "children": [{"table": TABLE, "columns": ["k"]}],
                    "namespace": "ns_k",
                    "orphan_policy": "remap",
                }
            ],
        )
        del cfg["sources"]
        self.parent = pa.table({"id": ["a", "b"]})
        self.child = self.child_table(clean().column("c"))
        declare_rest(cfg, {"parent": self.parent, TABLE: self.child})
        self.config = cfg
        self.facts = build_routing_facts(
            cfg,
            {"parent": self.parent, TABLE: self.child},
            registry=REGISTRY,
            source_loader_schemas=None,
            engine_version=ENGINE_VERSION,
            base_dir=None,
            instance_default_locale=None,
        )

    @staticmethod
    def child_table(c: Any) -> pa.Table:
        return pa.table({"k": pa.array(["a", "b"], pa.string()), "c": c})

    def run(self, child: Any, **kwargs: Any) -> Any:
        return run_fk_out_of_core(
            self.facts.plan,
            {"parent": self.parent, TABLE: child},
            config=self.config,
            key_provider=key_provider(),
            registry=REGISTRY,
            relationship_graph=self.facts.graph,
            **kwargs,
        )


@pytest.mark.parametrize("case", CASES)
def test_out_of_core_refuses_before_the_scratch_directory_exists(case: str, tmp_path: Path) -> None:
    build, text, kind = CASES[case]
    fk = FkFacts()
    scratch = tmp_path / "scratch"
    child = build().drop_columns(["id"]).append_column("k", fk.child.column("k"))
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        fk.run(child, temp_dir=scratch)
    _assert_refused(caught.value, text, kind)
    assert not scratch.exists()


# ---- the lazy source: footer first, then a column-only scan ----------------------------------


def test_a_lazy_source_is_refused_from_its_footer_with_no_batch_read(
    facts: Facts, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "z.parquet"
    pq.write_table(fixture("Z"), str(path))
    batches = Spy(monkeypatch, LazySource, "open_batches")
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        check_ingest_dates(facts.facts.plan, {TABLE: LazySource(str(path))}, REGISTRY)
    _assert_refused(caught.value, expected_text("Z"), "pandas_metadata")
    assert batches.calls == 0


def test_the_lazy_scan_reads_every_plain_date_field_and_judges_each_batch(
    facts: Facts, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    table = clean().append_column("p", clean().column("c"))
    path = tmp_path / "t.parquet"
    pq.write_table(table, str(path))
    asked: list[dict[str, Any]] = []
    closed: list[bool] = []

    class _Opened:
        batches = iter(f12().to_batches()[:1])

        def close(self) -> None:
            closed.append(True)

    def bad_open(self: Any, rows: int, **options: Any) -> _Opened:
        asked.append(options)
        return _Opened()

    monkeypatch.setattr(LazySource, "open_batches", bad_open)
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        check_ingest_dates(facts.facts.plan, {TABLE: LazySource(str(path))}, REGISTRY)
    _assert_refused(caught.value, TIME_OF_DAY, "date64_time_of_day")
    # The scan reads only the date fields, with the chunked route's bounded Parquet settings,
    # and closes the file even when a batch is refused.
    assert asked == [
        {
            "pre_buffer": False,
            "buffer_size": INPUT_BUFFER_BYTES,
            "use_threads": False,
            "columns": ["c", "p"],
        }
    ]
    assert closed == [True]


def test_date_scan_fields_puts_the_read_fields_first_in_schema_order() -> None:
    schema = pa.schema(
        [
            ("a", pa.timestamp("us")),
            ("n", pa.int64()),
            ("b", pa.date32()),
            ("s", pa.string()),
            ("c", pa.date64()),
        ]
    )
    assert date_scan_fields(schema, {"n"}) == ["a", "n", "b", "c"]
    assert date_scan_fields(schema, set()) == ["a", "b", "c"]


# ---- AT-M5: failure attribution is unchanged --------------------------------------------------


def test_a_date_read_beside_an_unconvertible_sibling_keeps_the_conversion_error(
    facts: Facts,
) -> None:
    table = pa.table(
        {
            "id": pa.array([0, 1], pa.int64()),
            "c": clean().column("c"),
            "tm": pa.array([1, 1], pa.time64("ns")),
        }
    )
    with pytest.raises(Exception) as caught:
        _run(facts, table)
    assert not isinstance(caught.value, SourceDateTypeUnsupportedError)
