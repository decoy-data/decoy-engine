"""Paired benchmark for the exact-values leaf (EXACT-PRODUCED-INTS, plan section 2.5).

One controller runs the same worker under two checkouts, interleaved, so machine drift hits both
sides. Each worker is a fresh interpreter with `PYTHONPATH=<checkout>/src`, builds its input
outside the timed region, times the assignment of the complete column on a fresh frame (the raw
`df[col] = values` on the baseline, `frame_values` plus the assignment on the candidate), and
checks the output outside the timing. The controller prints SHAs, import paths, versions, thread
count, every paired time and the median ratio, and exits nonzero on a mismatch in a control or a
missed budget.

    "$PY" tests/perf/exact_values/bench_exact_values.py --baseline "$BASE" --candidate "$CAND" \\
        --stage primitive --rows 1000000 --repeats 7

Stages: `primitive` (a raw list through `column_array(frame_values(values))` against the raw
assignment), `collected` (the same column after `CellColumn` classified it while a row loop
produced it, as the derived handler does) and `derived` (the real handler through the adapter) and `faker` (the faker handler on its Python pool
branch, an int pool, an unsigned pool and a string pool; the nullable ones are report-only). Run it on one idle test-node runner, never on the devbox. Nullable cases are
reported and never gate the exit code.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# case name -> (budget ratio or None for report-only, outputs must match the baseline)
CASES: dict[str, tuple[float | None, bool]] = {
    "int": (1.02, True),
    "uint": (1.02, True),
    "str": (1.05, True),
    "float": (1.05, True),
    "typed_int": (1.05, True),
    "int_none": (None, False),
    "uint_none": (None, False),
}
# The `faker` stage: the real handler on its Python pool branch (E5). Null-free cases carry the
# budget; the nullable ones are reported, because the parent rounds them to float.
FAKER_CASES: dict[str, tuple[float | None, bool]] = {
    "faker_int": (1.02, True),
    "faker_uint": (1.02, True),
    "faker_str": (1.05, True),
    # The keyed (deterministic reuse) pool branch: the sampler's picks go through the same store.
    "faker_keyed_int": (1.02, True),
    "faker_keyed_uint": (1.02, True),
    "faker_keyed_str": (1.05, True),
    "faker_int_none": (None, False),
    "faker_uint_none": (None, False),
}
CASES.update(FAKER_CASES)
BIG = 2**53 + 1
U_BIG = 2**63 + 5
WARMUP = 1


def _values(case: str, rows: int) -> Any:
    """The raw input for one case, built before any timing."""
    if case == "int":
        return [*range(rows - 1), BIG]
    if case == "uint":
        return [*range(rows - 1), U_BIG]
    if case == "str":
        return [f"v{i}" for i in range(rows)]
    if case == "float":
        return [i + 0.5 for i in range(rows)]
    if case == "typed_int":
        import numpy as np

        return np.arange(rows, dtype=np.int64)
    if case == "int_none":
        return [*range(rows - 2), None, BIG]
    if case == "uint_none":
        return [*range(rows - 2), None, U_BIG]
    raise SystemExit(f"unknown case {case}")


def _assign(frame: Any, values: Any, checked: Any, raw: Any, prepared: Any) -> None:
    """The timed step. `checked` is `produced_array`, the producers' entry (None on the parent,
    which assigns the values as they are). `prepared` is a `CellColumn` filled outside the timing
    (the `collected` stage), the shape a row loop leaves. A raw list is not a producer path any
    more, so it goes through `raw` (`frame_values`) and its timing is report-only."""
    if checked is None:
        frame["c"] = values
    elif prepared is not None:
        frame["c"] = checked(prepared)
    elif isinstance(values, list):
        from decoy_engine.internal.exact_values import column_array

        frame["c"] = column_array(raw(values))
    else:
        frame["c"] = checked(values)


def _check(case: str, frame: Any, values: Any, checked: Any) -> dict[str, Any]:
    """Output facts, taken outside the timed region."""
    import numpy as np
    import pandas as pd

    col = frame["c"]
    last = col.iloc[-1]
    facts: dict[str, Any] = {
        "dtype": str(col.dtype),
        "digest": int(pd.util.hash_pandas_object(col, index=False).sum()),
        "nulls": [int(i) for i in np.flatnonzero(col.isna().to_numpy())[:3]],
    }
    if case in {"int", "uint", "int_none", "uint_none"}:
        want = BIG if case.startswith("int") else U_BIG
        facts["last_exact"] = (not pd.isna(last)) and int(last) == want
    if case == "typed_int" and checked is not None:
        # The checked entry must hand back the very buffer it was given (pandas copies on assignment).
        facts["no_copy"] = bool(np.shares_memory(checked(values), values))
    return facts


def _worker(stage: str, case: str, rows: int, checkout: str) -> dict[str, Any]:
    import numpy as np
    import pandas as pd

    import decoy_engine

    path = str(Path(decoy_engine.__file__).resolve())
    if not path.startswith(str(Path(checkout).resolve())):
        raise SystemExit("worker imported decoy_engine from outside its checkout")
    checked: Any = None
    raw: Any = None
    try:
        from decoy_engine.internal.exact_values import frame_values as raw
        from decoy_engine.internal.exact_values import produced_array as checked
    except ImportError:
        pass
    if stage == "derived":
        return _derived_worker(rows, path, checked)
    if stage == "faker":
        return _faker_worker(case, rows, path)
    values = _values(case, rows)
    prepared = None
    if stage == "collected" and checked is not None and isinstance(values, list):
        from decoy_engine.internal.exact_values import CellColumn

        prepared = CellColumn()
        for value in values:
            prepared.append(value)
    times: list[float] = []
    frame = pd.DataFrame(index=pd.RangeIndex(rows))
    for _ in range(WARMUP + 1):
        frame = pd.DataFrame({"k": np.zeros(rows, dtype=np.int8)})
        start = time.perf_counter()
        _assign(frame, values, checked, raw, prepared)
        times.append(time.perf_counter() - start)
    return {"path": path, "seconds": times[-1], **_check(case, frame, values, checked)}


def _derived_worker(rows: int, path: str, checked: Any) -> dict[str, Any]:
    """The real derived handler through the adapter, one table of `rows` rows."""
    from types import SimpleNamespace

    import pyarrow as pa

    from decoy_engine.execution import PandasExecutionAdapter
    from decoy_engine.plan._types import ColumnSeed, SeedEnvelope, TableSeed
    from decoy_engine.providers_v2 import get_default_registry
    from decoy_engine.relationships._graph import RelationshipGraph
    from decoy_engine.relationships._namespace import NamespaceRegistry

    seed = ColumnSeed(
        namespace=None,
        strategy="derived",
        provider="x_nobackend",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=False,
        provider_config=(("expression", f"None if a == 7 else {BIG}"),),
        coherent_with=(),
    )
    table_seed = TableSeed(per_column=(("c", seed),), per_group=())
    plan: Any = SimpleNamespace(
        seed_envelope=SeedEnvelope(job_seed=b"\xca\xfe" * 4, per_table=(("t", table_seed),))
    )
    a = list(range(rows))
    table = pa.table({"a": pa.array(a, pa.int64()), "c": pa.array([0] * rows, pa.int64())})
    times: list[float] = []
    out = table
    for _ in range(WARMUP + 1):
        start = time.perf_counter()
        out = (
            PandasExecutionAdapter()
            .run_single(
                plan,
                table,
                registry=get_default_registry(),
                relationship_graph=RelationshipGraph(edges=(), ordering=()),
                namespace_registry=NamespaceRegistry(bindings=()),
            )
            .output
        )
        times.append(time.perf_counter() - start)
    col = out.column("c")
    return {
        "path": path,
        "seconds": times[-1],
        "dtype": str(col.type),
        "digest": hash(tuple(col.slice(0, 5).to_pylist())),
        "last_exact": col.to_pylist()[0] == BIG,
        "nulls": [i for i, v in enumerate(col.is_null().to_pylist()) if v][:3],
    }


def _faker_worker(case: str, rows: int, path: str) -> dict[str, Any]:
    """`FakerStrategyHandler.run` on the positional (non-deterministic reuse) pool branch, or the
    keyed (deterministic reuse) one for a `faker_keyed_*` case.

    The pool is built by hand and `PoolBuilder.build` returns it, so the run measures the store
    of the picked values, not the provider. The handler is the one the plan names; an untimed
    check afterwards proves the output holds pool values and counts the selection calls."""
    import zlib

    import numpy as np
    import pandas as pd

    from decoy_engine.execution._adapter import StrategyContext
    from decoy_engine.execution._strategies._faker import FakerStrategyHandler
    from decoy_engine.generation.pool import PoolBuilder, PoolCache, ValuePool
    from decoy_engine.plan._types import ColumnSeed
    from decoy_engine.providers_v2 import get_default_registry
    from decoy_engine.relationships._graph import RelationshipGraph
    from decoy_engine.relationships._namespace import NamespaceRegistry

    keyed = case.startswith("faker_keyed_")
    kind = case.removeprefix("faker_keyed_").removeprefix("faker_").removesuffix("_none")
    if kind == "int":
        pool_values: list[Any] = [*range(999), BIG]
    elif kind == "uint":
        pool_values = [*range(999), U_BIG]
    else:
        pool_values = [f"v{i}" for i in range(1000)]
    arr = np.empty(len(pool_values), dtype=object)
    arr[:] = pool_values
    arr.setflags(write=False)
    seed = b"\x01" * 8
    pool = ValuePool(
        values=arr, provider="person_first_name", locale="en_US", config_hash="bench",
        seed=seed, size=len(arr), build_time_ms=0.0, backend_type="faker", backend_version="v",
        distinct_count=len(arr),
    )  # fmt: skip
    calls = {"n": 0}

    def build(self: Any, **_: Any) -> Any:
        calls["n"] += 1
        return pool

    PoolBuilder.build = build  # type: ignore[method-assign,assignment]
    plan = ColumnSeed(
        namespace="ns", strategy="faker", provider="person_first_name", backend_type="faker",
        backend_version="v", cardinality_mode="reuse", deterministic=keyed,
        provider_config=(("pool_size", len(arr)),), coherent_with=(),
    )  # fmt: skip
    ctx = StrategyContext(
        registry=get_default_registry(), pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(bindings=()), job_seed=seed, mask_key=seed,
    )  # fmt: skip
    source = pd.Series(np.arange(rows, dtype=np.int64))
    if case.endswith("_none"):
        source = pd.Series(pd.array(source, dtype="Int64"))
        source.iloc[[1, 3]] = pd.NA
    times: list[float] = []
    out = source
    for _ in range(WARMUP + 1):
        frame = pd.DataFrame({"c": source})
        start = time.perf_counter()
        out, _w = FakerStrategyHandler().run(frame, "c", plan, ctx)
        times.append(time.perf_counter() - start)
    col = out["c"]
    members = set(pool_values)
    cells = [None if pd.isna(v) else (v if kind == "str" else int(v)) for v in col.iloc[:50_000]]
    return {
        "path": path,
        "seconds": times[-1],
        "dtype": str(col.dtype),
        "digest": zlib.crc32(repr(cells[:200]).encode()),
        "last_exact": all(c in members for c in cells if c is not None)
        and (kind == "str" or any(c in (BIG, U_BIG) for c in cells)),
        "nulls": [i for i, v in enumerate(col.isna().tolist()) if v][:3],
        "route_calls": calls["n"],
    }


def _git_sha(checkout: str) -> str:
    argv = ["git", "-C", checkout, "rev-parse", "HEAD"]
    return subprocess.run(argv, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603


def _run_worker(
    me: str, checkout: str, python: str, stage: str, case: str, rows: int
) -> dict[str, Any]:
    env = {**os.environ, "PYTHONPATH": str(Path(checkout) / "src")}
    cmd = [python, me, "--worker", "--checkout", checkout, "--stage", stage, "--case", case]
    done = subprocess.run(  # noqa: S603  fixed argv, interpreters the operator named
        [*cmd, "--rows", str(rows)], capture_output=True, text=True, env=env, check=True
    )
    return json.loads(done.stdout.strip().splitlines()[-1])


def _versions(python: str, checkout: str) -> str:
    code = (
        "import sys, numpy, pandas, pyarrow;"
        "print(sys.version.split()[0], numpy.__version__, pandas.__version__, pyarrow.__version__)"
    )
    env = {**os.environ, "PYTHONPATH": str(Path(checkout) / "src")}
    return subprocess.run(  # noqa: S603  fixed argv, interpreters the operator named
        [python, "-c", code], capture_output=True, text=True, env=env, check=True
    ).stdout.strip()


def _controller(args: argparse.Namespace) -> int:
    me = str(Path(__file__).resolve())
    py_base = args.python_baseline or sys.executable
    py_cand = args.python_candidate or sys.executable
    if args.stage == "derived":
        cases = ["derived"]
    elif args.stage == "faker":
        cases = list(FAKER_CASES)
    else:
        cases = [c for c in CASES if c not in FAKER_CASES]
    print(f"stage={args.stage} rows={args.rows} repeats={args.repeats} warmup={WARMUP}")
    print(f"threads={os.cpu_count()} backend=pandas-object-list")
    for label, checkout, python in (
        ("baseline", args.baseline, py_base),
        ("candidate", args.candidate, py_cand),
    ):
        print(
            f"{label}: sha={_git_sha(checkout)} python/numpy/pandas/pyarrow={_versions(python, checkout)}"
        )
    failures: list[str] = []
    for case in cases:
        budget, must_match = CASES.get(case, (1.02, False))
        base_t: list[float] = []
        cand_t: list[float] = []
        base_o: dict[str, Any] = {}
        cand_o: dict[str, Any] = {}
        for rep in range(args.repeats):
            order = ("base", "cand") if rep % 2 == 0 else ("cand", "base")
            for side in order:
                checkout, python = (
                    (args.baseline, py_base) if side == "base" else (args.candidate, py_cand)
                )
                got = _run_worker(me, checkout, python, args.stage, case, args.rows)
                (base_t if side == "base" else cand_t).append(got["seconds"])
                if side == "base":
                    base_o = got
                else:
                    cand_o = got
        ratios = [c / b for b, c in zip(base_t, cand_t, strict=True)]
        median = statistics.median(ratios)
        print(f"[{case}] import paths: {base_o['path']} | {cand_o['path']}")
        print(f"[{case}] baseline seconds: {[round(t, 4) for t in base_t]}")
        print(f"[{case}] candidate seconds: {[round(t, 4) for t in cand_t]}")
        print(
            f"[{case}] median ratio {median:.3f} budget {budget} dtype {base_o['dtype']} -> {cand_o['dtype']}"
        )
        if not cand_o.get("last_exact", True):
            failures.append(f"{case}: candidate sentinel is not exact")
        if args.stage == "faker" and not (cand_o.get("route_calls", 0) > 0):
            failures.append(f"{case}: the changed pool branch was not reached")
        if cand_o.get("nulls") != base_o.get("nulls"):
            failures.append(f"{case}: null positions differ")
        if must_match and (base_o["dtype"], base_o["digest"]) != (
            cand_o["dtype"],
            cand_o["digest"],
        ):
            failures.append(f"{case}: control output differs from the baseline")
        if cand_o.get("no_copy") is False:
            failures.append(f"{case}: a typed buffer was copied")
        if args.stage == "primitive" and case != "typed_int":
            # A raw list is not a producer path any more (`produced_array` refuses it), so its
            # timing is reported; the typed buffer, `collected` and `derived` keep their budgets.
            print(f"[{case}] raw-list timing is report-only")
        elif budget is not None and median > budget:
            failures.append(f"{case}: median ratio {median:.3f} is over {budget}")
    for line in failures:
        print("FAIL", line)
    print("EXIT-OK" if not failures else "EXIT-FAIL")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parser.add_argument("--baseline", help="checkout holding the parent revision")
    parser.add_argument("--candidate", help="checkout holding the candidate revision")
    parser.add_argument(
        "--stage", choices=["primitive", "collected", "derived", "faker"], default="primitive"
    )
    parser.add_argument("--rows", type=int, default=1_000_000)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument(
        "--python-baseline", help="interpreter for the baseline (default: this one)"
    )
    parser.add_argument(
        "--python-candidate", help="interpreter for the candidate (default: this one)"
    )
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--checkout", help=argparse.SUPPRESS)
    parser.add_argument("--case", default="int", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(_worker(args.stage, args.case, args.rows, args.checkout)))
        return 0
    if not (args.baseline and args.candidate):
        parser.error("--baseline and --candidate are required")
    if args.repeats < 7:
        parser.error("--repeats must be at least 7")
    return _controller(args)


if __name__ == "__main__":
    sys.exit(main())
