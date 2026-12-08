"""GEN-PER-COLUMN S0c: IPC digests of every generation fixture, recorded on engine `7d411754a`.

`_main_digests.py` holds one sha256 per output table, taken from `run_generation` on the commit it
names. Every later slice of the row must leave each digest alone: a plan that moves from the
whole-table route to the streamed core keeps its bytes. Each fixture runs twice, with no sink and
with a bounded sink, and both runs match the same digest. A mismatch is a byte change, so the fix
is in the code, never in the digest file.

`expected_route` says where the fixture runs: on the streamed core (`core`) or the whole-table
route (`legacy`). Each run asserts it beside the digest.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.generation import _streamed
from decoy_engine.generation._admission import ADMISSION_MATRIX
from decoy_engine.generation._streamed import run_generation
from decoy_engine.internal.faker_setup import register_faker_provider, unregister_faker_provider
from tests.unit.generation._cf_routes_support import fitted, stat
from tests.unit.generation.relational._support import per_parent
from tests.unit.generation.stream import _main_digests
from tests.unit.generation.stream._support import ipc_bytes
from tests.unit.generation.test_declared_types_routes import build as build_declared
from tests.unit.generation.test_declared_types_routes import fixtures as declared_fixtures
from tests.unit.generation.test_declared_types_routes import parts
from tests.unit.generation.test_reference_fanout import QA
from tests.unit.generation.test_reference_fanout import _config as fanout_config
from tests.unit.generation.test_reference_fanout import _write_snapshot as write_fanout
from tests.unit.generation.unique._gu_e2_support import cfg, ref, seq_parent, table

ROWS = 30
# Seven does not divide 30, so every table with rows spans several batches and ends on a short one.
BATCH = 7

SEQ = {"name": "id", "type": "sequence", "start": 1}
CID = {"name": "cid", "type": "sequence", "start": 1}
GROUP = {"name": "g", "type": "categorical", "categories": ["x", "y"]}
CONSTANT = {"name": "k", "type": "constant", "value": 7}
POOLED = {"name": "who", "type": "faker", "faker_type": "first_name"}
HELD_FORMULA = {"name": "h", "type": "formula", "formula": "1"}


@dataclass(frozen=True)
class Fixture:
    name: str
    config: Callable[[Path], dict[str, Any]]
    expected_route: str
    # Faker providers the plan names, registered for the run only.
    providers: dict[str, Callable[[Any], Any]] = field(default_factory=dict)


def _one(columns: list[dict[str, Any]], rows: int = ROWS) -> dict[str, Any]:
    return cfg([table("t", rows, columns)])


def _fixed(config: dict[str, Any]) -> Callable[[Path], dict[str, Any]]:
    return lambda _tmp: config


# 1. Every admitted kind but `statistical`, with one held `formula` sibling.
def _kind_fixture(kind: str) -> Fixture:
    def config(tmp: Path) -> dict[str, Any]:
        built = build_declared(declared_fixtures(tmp)[kind], ROWS, None)
        next(t for t in built["tables"] if t["name"] == "t")["generate_columns"].append(
            dict(HELD_FORMULA)
        )
        return built

    return Fixture(f"kind_{kind}", config, "core")


# 2. Each held code, with the held column first, in the middle and last among admitted columns.
# `reads` marks a column that needs `id` or `g` declared before it, so its "first" slot is the first
# one after them.
HELD_COLUMNS: dict[str, tuple[bool, dict[str, Any]]] = {
    "unique": (
        False,
        {
            "name": "h",
            "type": "categorical",
            "categories": [f"v{i}" for i in range(40)],
            "unique": True,
        },
    ),
    "formula": (False, dict(HELD_FORMULA)),
    "derived": (True, {"name": "h", "type": "derived", "expression": "id * 2"}),
    "grouped_series": (
        True,
        {
            "name": "h",
            "type": "grouped_series",
            "group_by": "g",
            "order_by": "id",
            "generator": "monotone_walk",
        },
    ),
    "group_key": (
        True,
        {"name": "h", "type": "group_key", "group_by": "g", "length": 8, "prefix": "G-"},
    ),
    "derived_aggregate": (
        True,
        {"name": "h", "type": "derived_aggregate", "op": "sum", "column": "id"},
    ),
    "categorical_condition_on": (
        True,
        {
            "name": "h",
            "type": "categorical",
            "categories": ["a", "b"],
            "condition_on": "g",
            "by": {"x": {"weights": [2, 3]}},
        },
    ),
}
ADMITTED = [SEQ, GROUP, CONSTANT, POOLED]


def _position_fixture(code: str, where: str) -> Fixture:
    reads, held = HELD_COLUMNS[code]
    index = {"first": 2 if reads else 0, "middle": 3, "last": len(ADMITTED)}[where]
    columns = [*ADMITTED[:index], held, *ADMITTED[index:]]
    return Fixture(f"held_{code}_{where}", _fixed(_one(columns)), "core")


def _core_fixtures() -> list[Fixture]:
    kinds = sorted(k for k, (ok, _) in ADMISSION_MATRIX.items() if ok and k != "statistical")
    found = [_kind_fixture(k) for k in kinds]
    found += [_position_fixture(c, w) for c in HELD_COLUMNS for w in ("first", "middle", "last")]
    parent = table("p", 10, [SEQ, dict(HELD_FORMULA)])
    shapes = {
        # 3. A declared output type, a null probability, and floats that hold -0.0.
        "held_output_types": [
            SEQ,
            CONSTANT,
            {**HELD_FORMULA, "output_type": "int"},
            {"name": "d", "type": "derived", "expression": "id * 2", "output_type": "decimal(2)"},
        ],
        "held_null_probability": [
            SEQ,
            POOLED,
            {**HELD_FORMULA, "null_probability": 0.3},
            {"name": "d", "type": "derived", "expression": "id * 2", "null_probability": 0.5},
        ],
        # A float column, admitted and held, that holds -0.0: the IPC bytes tell it from 0.0.
        "held_negative_zero": [
            SEQ,
            {"name": "nz", "type": "constant", "value": -0.0},
            {"name": "hz", "type": "derived", "expression": "id * -0.0"},
        ],
        # 4. A zero-row table with a held column and an admitted column.
        "zero_rows_held": None,
    }
    for name, columns in shapes.items():
        rows = 0 if columns is None else ROWS
        found.append(
            Fixture(
                name, _fixed(_one(columns or [SEQ, CONSTANT, dict(HELD_FORMULA)], rows)), "core"
            )
        )
    found += [
        # 4. A zero-row child of a table with a held column.
        Fixture(
            "zero_row_child_of_held_parent",
            _fixed(cfg([parent, table("c", 0, [CID, ref("pid", "p")])])),
            "core",
        ),
        # 5. A streamed reference declared before a held column, under a parent whose held column
        # is not its key.
        Fixture(
            "child_reference_before_held",
            _fixed(
                cfg(
                    [
                        table(
                            "p", 12, [SEQ, {"name": "h", "type": "derived", "expression": "id * 2"}]
                        ),
                        table("c", ROWS, [CID, ref("pid", "p"), dict(HELD_FORMULA)]),
                    ]
                )
            ),
            "core",
        ),
    ]
    return found


# The `statistical` kind has no core fixture: a table with a held column and a statistical column
# stays whole-table (rule E), so its named control is the legacy fixture below.
NAMED_LEGACY_KIND = {"statistical": "legacy_statistical_held_formula"}


def _legacy_fixtures() -> list[Fixture]:
    def fitted_reference(tmp: Path) -> dict[str, Any]:
        return fanout_config(write_fanout(tmp, QA), parents=10, children=20)

    def statistical(tmp: Path) -> dict[str, Any]:
        return _one([stat(fitted(tmp), "price"), dict(HELD_FORMULA)])

    unique_pair = cfg(
        [
            seq_parent("pa", 10),
            seq_parent("pb", 10),
            table("j", 20, [ref("a", "pa"), ref("b", "pb")], unique_together=[["a", "b"]]),
        ]
    )
    held_key = cfg(
        [
            table(
                "p",
                10,
                [
                    {"name": "n", "type": "sequence", "start": 1},
                    {"name": "id", "type": "derived", "expression": "n * 10"},
                ],
            ),
            table("c", 20, [CID, ref("pid", "p")]),
        ]
    )
    unique_faker = {"name": "c", "type": "faker", "unique": True}
    tag = lambda f: f.bothify("????-######")
    return [
        # (A) A `unique_together` pair of references, and a fitted reference.
        Fixture("legacy_unique_pair", _fixed(unique_pair), "legacy"),
        Fixture("legacy_fitted_reference", fitted_reference, "legacy"),
        # (B) A custom provider and an override of a built-in name, both `unique: true`.
        Fixture(
            "legacy_custom_unique_faker",
            _fixed(_one([SEQ, {**unique_faker, "faker_type": "s0c_custom_tag"}], 20)),
            "legacy",
            {"s0c_custom_tag": tag},
        ),
        Fixture(
            "legacy_override_unique_faker",
            _fixed(_one([SEQ, {**unique_faker, "faker_type": "city"}], 20)),
            "legacy",
            {"city": tag},
        ),
        # (C) A per-parent aggregate.
        Fixture("legacy_per_parent_aggregate", _fixed(per_parent()), "legacy"),
        # (D) A held parent key.
        Fixture("legacy_held_parent_key", _fixed(held_key), "legacy"),
        # (E) A statistical column with a held sibling, and a formula with `references`.
        Fixture("legacy_statistical_held_formula", statistical, "legacy"),
        Fixture(
            "legacy_formula_references",
            _fixed(
                _one(
                    [
                        {"name": "f", "type": "categorical", "categories": ["a", "b"]},
                        {
                            "name": "dep",
                            "type": "formula",
                            "formula": "f'{f}!'",
                            "references": ["f"],
                        },
                    ]
                )
            ),
            "legacy",
        ),
        # (F) A table of positive row count whose only column is a formula.
        Fixture("legacy_only_formula", _fixed(_one([dict(HELD_FORMULA)])), "legacy"),
    ]


FIXTURES: dict[str, Fixture] = {f.name: f for f in [*_core_fixtures(), *_legacy_fixtures()]}


@contextmanager
def _providers(wanted: dict[str, Callable[[Any], Any]]) -> Iterator[None]:
    for name, fn in wanted.items():
        register_faker_provider(name, fn)
    try:
        yield
    finally:
        for name in wanted:
            unregister_faker_provider(name)


def _refilled(table: pa.Table) -> pa.Table:
    """The table with the bytes under null slots rebuilt the way the generator builds them.

    Parquet does not keep what sits under a null slot, so a table read back from the sink differs
    from the in-memory one in those bytes only. Every non-null cell and every type is untouched.
    """
    return pa.table(
        {
            n: pa.array(table.column(n).to_pylist(), type=table.column(n).type)
            for n in table.column_names
        }
    )


def observed(
    fixture: Fixture, tmp: Path, *, sink: bool, routes: list[str] | None = None
) -> dict[str, str]:
    """The sha256 of each output table's IPC bytes.

    The tables come from `result.tables` whenever the result carries them, also when a sink was
    supplied: a plan that takes the whole-table route returns its tables and writes no file. The
    sink is read back only for a run that streamed. `routes` collects `core` or `legacy`.
    """
    real = _streamed._run_legacy
    ran: list[str] = []

    def spy(*args: Any, **kwargs: Any) -> Any:
        ran.append("legacy")
        return real(*args, **kwargs)

    with _providers(fixture.providers), pytest.MonkeyPatch.context() as mp:
        mp.setattr(_streamed, "_run_legacy", spy)
        prepared, kwargs = parts(fixture.config(tmp))
        out = tmp / "out"
        result = run_generation(
            prepared,
            batch_rows=BATCH,
            legacy_kwargs=kwargs,
            sink=ParquetTransactionalSink(out) if sink else None,
        )
    if routes is not None:
        routes.append(ran[0] if ran else "core")
    if result.tables is not None:
        tables = result.tables
    else:
        tables = {
            name: _refilled(pq.read_table(out / f"{name}.parquet")) for name in result.row_counts
        }
    return {name: hashlib.sha256(ipc_bytes(t)).hexdigest() for name, t in sorted(tables.items())}


@pytest.mark.parametrize("sink", [False, True], ids=["no_sink", "sink"])
@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_output_bytes_match_the_digests_recorded_on_main(
    tmp_path: Path, name: str, sink: bool
) -> None:
    routes: list[str] = []
    assert (
        observed(FIXTURES[name], tmp_path, sink=sink, routes=routes) == _main_digests.DIGESTS[name]
    )
    assert routes == [FIXTURES[name].expected_route]


def test_the_digest_file_and_the_fixtures_name_the_same_plans() -> None:
    assert set(_main_digests.DIGESTS) == set(FIXTURES)
    assert {f.expected_route for f in FIXTURES.values()} <= {"core", "legacy"}


def test_every_admitted_kind_has_a_core_fixture_or_a_named_legacy_one() -> None:
    admitted = {k for k, (ok, _) in ADMISSION_MATRIX.items() if ok}
    uncovered = {
        k
        for k in admitted
        if f"kind_{k}" not in FIXTURES and NAMED_LEGACY_KIND.get(k) not in FIXTURES
    }
    assert not uncovered


def test_the_legacy_controls_cover_each_rule() -> None:
    legacy = {n for n, f in FIXTURES.items() if f.expected_route == "legacy"}
    assert {
        "legacy_unique_pair",
        "legacy_fitted_reference",
        "legacy_custom_unique_faker",
        "legacy_override_unique_faker",
        "legacy_per_parent_aggregate",
        "legacy_held_parent_key",
        "legacy_statistical_held_formula",
        "legacy_formula_references",
        "legacy_only_formula",
    } <= legacy
