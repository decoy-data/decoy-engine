"""Jobs that succeed before the nullable-int fix must produce the same output after it.

Each scenario's result (tables, schema, pandas metadata, warnings, row errors and quality
metrics) is recorded in `c5c_a_unchanged_jobs.json`, captured from the tree before the fix.
The `predicate_reads_faker_column` entry was re-pinned for FREEZE-O1: `n` is read by a `when:` and
holds a null, so it is `int64` (not `double`) in the output.
The `zero_row_gate` and `derived_reads_faker_column` entries were re-pinned for GATED-TYPE-LEAK: a
gate that selects no row leaves the source `int64` column as `int64`, not `double`.
The `derived_reads_faker_column` entry was re-pinned again for EXACT-PRODUCED-INTS E1: `d` is a
`derived` column that yields an integer on some rows and a missing value on others, so it is now a
nullable `int64` column (rows `2`, `None`, `4`, `3`), not `float64` (`2.0`, `None`, ...). This is the
contract change recorded in changelog.d/exact-produced-ints-e1.md.
The `gate_row_error_remap` entry was re-pinned for EXACT-PRODUCED-INTS E6b: the row whose
`bucketize` failed keeps its row error, and its failed cell `a` is now missing (`None`, not `'bad'`)
in the direct return. This is item 1 of the E6b compatibility entry. Every other field is unchanged.
Regenerate only on purpose: `C5C_A_WRITE_GOLDENS=1 pytest <this file>`.

The row values of the four faker/hash scenarios were re-pinned under F13 because job_seed keying
was removed (they now derive from the shared throwaway secret); every other field is unchanged. The same four were re-pinned again for MASK-VALUE-KEYED S1b:
a value-keyed pool is now built from the mask key, so only the faked row values moved.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution.native._companion_status import native_companion_status
from tests.unit.execution import _c5c_a_support as sup
from tests.unit.execution.test_c5c_a_gate_and_writers import composite_before_faker_job

pytestmark = pytest.mark.filterwarnings("ignore")

_GOLDEN = Path(__file__).parent / "c5c_a_unchanged_jobs.json"


def _snapshot(result: Any) -> str:
    tables = {
        name: {
            "schema": str(tbl.schema),
            "metadata": {k.decode(): v.decode() for k, v in (tbl.schema.metadata or {}).items()},
            "rows": [repr(r) for r in tbl.to_pylist()],
        }
        for name, tbl in sorted(result.outputs.items())
    }
    doc = {
        "tables": tables,
        "warnings": [repr(w) for w in result.warnings],
        "row_errors": [repr(r) for r in result.row_errors],
        "quality_metrics": result.quality_metrics,
    }
    return json.dumps(doc, sort_keys=True, default=repr)


_LIBRARY_VERSION_KEYS = ("creator", "pandas_version")


def _version_free(snapshot: str) -> str:
    """The snapshot minus library version stamps, so a pyarrow or pandas patch release is not a diff."""
    doc = json.loads(snapshot)
    for table in doc["tables"].values():
        raw = table["metadata"].get("pandas")
        if raw is not None:
            meta = json.loads(raw)
            for key in _LIBRARY_VERSION_KEYS:
                meta.pop(key, None)
            table["metadata"]["pandas"] = json.dumps(meta, sort_keys=True)
    return json.dumps(doc, sort_keys=True)


def _faker(**kw: Any) -> Any:
    return sup.faker_seed(**kw)


def _s_null_free_int() -> Any:
    table = pa.table({"n": pa.array([1, 2, 3, 2], type=pa.int64())})
    return sup.run(sup.plan_of({"n": _faker()}), table)


def _flags_table(n: pa.Array, **extra: Any) -> pa.Table:
    cols: dict[str, Any] = {"n": n, "f": pa.array([1, 0, 1, 0])}
    cols.update(extra)
    return pa.table(cols)


_NULLABLE = pa.array([1, None, 3, 2], type=pa.int64())


def _s_zero_row_gate() -> Any:
    plan = sup.plan_of({"n": _faker(when="f == 99"), "f": sup.seed_of("passthrough")})
    return sup.run(plan, _flags_table(_NULLABLE))


def _s_predicate_reads_faker_column() -> Any:
    plan = sup.plan_of(
        {
            "n": _faker(when="f == 99"),
            "f": sup.seed_of("passthrough"),
            "s": sup.seed_of("redact", when="n > 1"),
        }
    )
    return sup.run(plan, _flags_table(_NULLABLE, s=pa.array(["a", "b", "c", "d"])))


def _s_derived_reads_faker_column() -> Any:
    plan = sup.plan_of(
        {
            "n": _faker(when="f == 99"),
            "f": sup.seed_of("passthrough"),
            "d": sup.seed_of("derived", expression="n + 1"),
        }
    )
    return sup.run(plan, _flags_table(_NULLABLE, d=pa.array([0.0, 0.0, 0.0, 0.0])))


def _s_group_by_sibling() -> Any:
    plan = sup.plan_of(
        {
            "n": _faker(),
            "g": sup.seed_of("group_key", group_by="n", length=8),
        }
    )
    table = pa.table({"n": _NULLABLE, "g": pa.array(["a", "b", "c", "d"])})
    return sup.run(plan, table)


def _s_int64_metadata_source() -> Any:
    df = pd.DataFrame({"n": pd.array([1, None, 3, 2], dtype="Int64")})
    table = pa.Table.from_pandas(df, preserve_index=False)
    return sup.run(sup.plan_of({"n": _faker()}), table)


def _s_all_null() -> Any:
    table = pa.table({"n": pa.array([None, None], type=pa.int64())})
    return sup.run(sup.plan_of({"n": _faker()}), table)


def _s_empty() -> Any:
    table = pa.table({"n": pa.array([], type=pa.int64())})
    return sup.run(sup.plan_of({"n": _faker()}), table)


def _s_redact_under_na_predicate() -> Any:
    flags = pd.array([1, None, 1, 0], dtype="Int64")
    table = pa.Table.from_pandas(
        pd.DataFrame({"f": flags, "s": ["a", "b", "c", "d"]}), preserve_index=False
    )
    plan = sup.plan_of({"s": sup.seed_of("redact", when="f == 1"), "f": sup.seed_of("passthrough")})
    return sup.run(plan, table)


def _s_gate_row_error_remap() -> Any:
    flags = pd.array([1, 1, 0, 1], dtype="Int64")
    table = pa.Table.from_pandas(
        pd.DataFrame({"f": flags, "a": ["10", "bad", "30", "40"]}), preserve_index=False
    )
    plan = sup.plan_of(
        {
            "a": sup.seed_of("bucketize", when="f == 1", width=10),
            "f": sup.seed_of("passthrough"),
        }
    )
    return sup.run(plan, table)


def _s_earlier_composite_writer() -> Any:
    return composite_before_faker_job([1, None, 3])


_SCENARIOS: dict[str, Callable[[], Any]] = {
    "earlier_composite_writer": _s_earlier_composite_writer,
    "null_free_int": _s_null_free_int,
    "zero_row_gate": _s_zero_row_gate,
    "predicate_reads_faker_column": _s_predicate_reads_faker_column,
    "derived_reads_faker_column": _s_derived_reads_faker_column,
    "group_by_sibling": _s_group_by_sibling,
    "int64_metadata_source": _s_int64_metadata_source,
    "all_null": _s_all_null,
    "empty": _s_empty,
    "redact_under_na_predicate": _s_redact_under_na_predicate,
    "gate_row_error_remap": _s_gate_row_error_remap,
}


def _load() -> dict[str, str]:
    return json.loads(_GOLDEN.read_text()) if _GOLDEN.exists() else {}


@pytest.mark.skipif(not os.environ.get("C5C_A_WRITE_GOLDENS"), reason="golden writer")
def test_write_goldens() -> None:
    _GOLDEN.write_text(
        json.dumps({k: _snapshot(fn()) for k, fn in _SCENARIOS.items()}, indent=1, sort_keys=True)
        + "\n"
    )


# The goldens were captured without the companion. With it, a faker column that draws values runs
# the compiled index kernel and the route evidence names that kernel (#1102), so its backend moves
# from the oracle to `rust_pool_select`. Only these (scenario, column) pairs move; the rest stay.
_POOL_DRAWN_WITH_COMPANION = {
    "earlier_composite_writer": {"n"},
    "null_free_int": {"n"},
    "group_by_sibling": {"n"},
    "int64_metadata_source": {"n"},
}


def _golden_for_this_install(name: str, golden: str) -> str:
    columns = _POOL_DRAWN_WITH_COMPANION.get(name)
    if not columns or not native_companion_status().ok:
        return golden
    doc = json.loads(golden)
    for entry in doc["quality_metrics"]["full_frame_backends"]["columns"]:
        if entry["column"] in columns:
            assert entry["executed_backend"] == "pandas_oracle"
            entry["executed_backend"] = "rust_pool_select"
    return json.dumps(doc, sort_keys=True)


@pytest.mark.parametrize("name", sorted(_SCENARIOS))
def test_job_output_is_unchanged(name: str) -> None:
    golden = _load()
    assert name in golden, "golden missing; regenerate from the pre-fix tree"
    want = _golden_for_this_install(name, golden[name])
    assert _version_free(_snapshot(_SCENARIOS[name]())) == _version_free(want)
