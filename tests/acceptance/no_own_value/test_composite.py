"""NO-OWN-VALUE S3a-cover: composite members never deliver the row's own source value.

AT-C1 to AT-C9 and AT-C11, over the stock pools. Every expectation comes from `_cases.py`:
`derive`, the frame encoding and plain list scans. Pinned tuples are found by searching for a
tuple that draws its own value on the first pick under the pipeline's mask key and the group
namespace, so each cell is red on a build without the rule for a certain reason.

AT-C10 (peak memory and time at 1M and 10M rows) is a measurement run on a test node, not a cell.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.value_keyed import (
    COMPOSITE_DOMAIN_POOL_DEFAULT,
    COMPOSITE_EMAIL_FORMAT_DEFAULT,
)
from decoy_engine.execution._chunked import check_chunked_compatibility
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._runner import WorkNode
from decoy_engine.execution._strategies._composite import CompositeHandler
from decoy_engine.generation.composite import (
    CompositeError,
    CompositeNameEmail,
    composite_custom,
    composite_name_email,
    composite_person,
    composite_provider,
    frame_members,
    load_locality_table,
)
from decoy_engine.generation.composite import _frames as frames_module
from decoy_engine.generation.composite._locality import CandidateMemo, locality
from decoy_engine.generation.pool import GenerationError, faker_key_bytes
from decoy_engine.generation.pool._own_value import OWN_SUFFIX
from decoy_engine.plan import PlanCompileError
from decoy_engine.providers_v2 import ProviderSpec, get_default_registry
from decoy_engine.relationships import build_namespace_registry
from tests._declared_schema import UNDECLARED_ON_PURPOSE_SETTINGS
from tests.acceptance.geo_keep._delivery import (
    TABLE,
    deliver,
    group_columns,
    leak_report,
    raw_config,
    rows,
    source_table,
)
from tests.acceptance.no_own_value._cases import (
    CANDIDATE_KEYS,
    PIPELINE_KEY,
    column_seed,
    latent_word,
    member_oracle,
    own_cells,
    self_picking_tuple,
    stock_pool,
    tuple_frame,
    varied_candidates,
)
from tests.acceptance.no_own_value._delivery import assert_delivered_clean, text_spelling

KEY = PIPELINE_KEY
NS = "ns/cover"
VALIDATE = {"validators": [{"name": "leak_check"}]}
PRACTICE = tuple(f"{c}, {s} {z}" for c, s, z in load_locality_table())


def _filler(column: str, j: int) -> Any:
    if column == "dob":
        return dt.date(1990, 1, 1) + dt.timedelta(days=j)
    return f"{column}-{j}"


# -- generator-level runs --------------------------------------------------------------------------


def _spec(key: bytes = KEY, namespace: str = NS) -> ProviderSpec:
    return ProviderSpec(locale=None, deterministic=True, namespace=namespace, seed=key, extra={})


def run_generator(
    generator: Any,
    order: Sequence[str],
    data: Sequence[Sequence[Any]],
    *,
    key: bytes = KEY,
    namespace: str = NS,
) -> dict[str, list[Any]]:
    """The handler's call: frames keyed on the group `order`, a typed source for every output."""
    sources = {c: pd.Series([r[i] for r in data], dtype=object) for i, c in enumerate(order)}
    out = generator.generate_bundle(
        _spec(key, namespace),
        len(data),
        deterministic=True,
        frames=frame_members([sources[c] for c in order]),
        member_sources=sources,
    )
    return {c: list(s) for c, s in out.items()}


NAME_EMAIL_ORDER = ("email", "first_name", "last_name")
PERSON_ORDER = ("dob", "email", "first_name", "last_name")
PROVIDER_ORDER = ("npi", "practice_address", "provider_name")

_POOL_PROVIDER = {
    "first_name": "person_first_name",
    "last_name": "person_last_name",
    "dob": "person_dob",
    "provider_name": "person_name",
}


def _pool(column: str) -> Sequence[Any]:
    if column == "practice_address":
        return PRACTICE
    return stock_pool(_POOL_PROVIDER[column], KEY, NS)


def _name_email() -> Any:
    return composite_name_email(coherent_namespace=NS)


def _person() -> Any:
    return composite_person(coherent_namespace=NS)


def _provider() -> Any:
    return composite_provider(coherent_namespace=NS)


# (generator factory, group order, member column, word of the first latent)
CELLS: dict[str, tuple[Callable[[], Any], tuple[str, ...], str, int]] = {
    "name_email.first_name": (_name_email, NAME_EMAIL_ORDER, "first_name", 0),
    "name_email.last_name": (_name_email, NAME_EMAIL_ORDER, "last_name", 1),
    "person.first_name": (_person, PERSON_ORDER, "first_name", 0),
    "person.last_name": (_person, PERSON_ORDER, "last_name", 1),
    "person.dob": (_person, PERSON_ORDER, "dob", 3),
    "provider.provider_name": (_provider, PROVIDER_ORDER, "provider_name", 1),
    "provider.practice_address": (_provider, PROVIDER_ORDER, "practice_address", 2),
}


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_at_c2_a_pinned_self_picking_member_is_never_delivered(cell: str) -> None:
    make, order, column, part = CELLS[cell]
    pool = _pool(column)
    position = order.index(column)
    pinned = self_picking_tuple(
        KEY,
        NS,
        varied_candidates(order, column, pool, _filler),
        [(position, part, pool)],
    )
    assert pool[latent_word(KEY, NS, tuple_frame(pinned), part) % len(pool)] == pinned[position]
    delivered = run_generator(make(), order, [pinned] * 3)[column]
    assert own_cells(pd.Series([pinned[position]] * 3, dtype=object), pd.Series(delivered)) == 0
    expected = member_oracle(KEY, NS, pinned, position, part, pool)
    assert delivered == [expected] * 3


# -- pipeline plumbing -----------------------------------------------------------------------------


def fixed_columns(provider: str, names: Sequence[str]) -> list[dict[str, Any]]:
    return [
        {
            "name": n,
            "dtype": "string",
            "strategy": "faker",
            "provider": provider,
            "coherent_with": [m for m in names if m != n],
        }
        for n in names
    ]


def custom_columns(bundle: list[dict[str, Any]], names: Sequence[str]) -> list[dict[str, Any]]:
    return [
        {
            "name": n,
            "dtype": "string",
            "strategy": "faker",
            "provider": "composite_custom",
            "provider_config": {"bundle": bundle},
            "coherent_with": [m for m in names if m != n],
        }
        for n in names
    ]


def group_namespace(
    columns: list[dict[str, Any]], tmp: Path, group: Sequence[str], **extras: Any
) -> str:
    """The namespace the handler reads for the group, from the compiled registry."""
    config = PipelineConfig.model_validate(raw_config(columns, tmp, extras=extras)).model_dump()
    found = build_namespace_registry(config, SimpleNamespace(relationships=())).for_column(
        TABLE, tuple(sorted(group))
    )
    assert found is not None
    return found


def text_table(**cols: Sequence[Any]) -> pa.Table:
    n = len(next(iter(cols.values())))
    return pa.table(
        {"rid": pa.array([f"r{i:05d}" for i in range(n)])}
        | {k: pa.array(list(v), type=pa.string()) for k, v in cols.items()}
    )


def delivered_column(result: Any, column: str) -> list[Any]:
    return [r[column] for r in rows(result)]


BUNDLE_STATE_FIRST = [
    {"column": "a", "provider": "address_state"},
    {"column": "b", "provider": "person_first_name"},
]


def test_at_c1_no_candidate_key_lets_a_custom_member_keep_its_value() -> None:
    """The small `address_state` slot (index 0) and the large first-name slot (index 1)."""
    states = stock_pool("address_state", KEY, NS + "#0")
    data = [(s, f"x{i}") for i, s in enumerate(sorted(set(states)))] * 2
    for key in CANDIDATE_KEYS[:200]:
        out = run_generator(
            composite_custom(coherent_namespace=NS, bundle=BUNDLE_STATE_FIRST),
            ("a", "b"),
            data,
            key=key,
        )
        for i, column in enumerate(("a", "b")):
            same = [d == r[i] for d, r in zip(out[column], data, strict=True)]
            assert not any(same), (key, column)


@pytest.mark.parametrize("slot", [0, 1])
def test_at_c1_the_pipeline_with_a_pinned_key_keeps_neither_slot(tmp_path: Path, slot: int) -> None:
    columns = custom_columns(BUNDLE_STATE_FIRST, ("a", "b"))
    ns = group_namespace(columns, tmp_path, ("a", "b"))
    pools = [
        stock_pool("address_state", KEY, ns + "#0"),
        stock_pool("person_first_name", KEY, ns + "#1"),
    ]
    column = ("a", "b")[slot]
    pinned = self_picking_tuple(
        KEY,
        ns,
        varied_candidates(("a", "b"), column, pools[slot], _filler),
        [(slot, slot, pools[slot])],
    )
    n = 2000
    table = text_table(a=[pinned[0]] * n, b=[pinned[1]] * n)
    result = deliver(columns, table, tmp_path / "run", extras=VALIDATE)
    assert_delivered_clean(
        table.column(column).to_pylist(), result.outputs[TABLE], column, text_spelling
    )
    expected = member_oracle(KEY, ns, pinned, slot, slot, pools[slot])
    assert delivered_column(result, column) == [expected] * n
    assert leak_report(columns, tmp_path / "v", result.outputs[TABLE], table).passed


@pytest.mark.parametrize(
    ("column", "part", "provider"),
    [("first_name", 0, "person_first_name"), ("last_name", 1, "person_last_name")],
)
def test_at_c2_name_email_pipeline_delivers_no_own_row(
    tmp_path: Path, column: str, part: int, provider: str
) -> None:
    columns = fixed_columns("composite_name_email", NAME_EMAIL_ORDER)
    ns = group_namespace(columns, tmp_path, NAME_EMAIL_ORDER)
    pool = stock_pool(provider, KEY, ns)
    position = NAME_EMAIL_ORDER.index(column)
    pinned = self_picking_tuple(
        KEY,
        ns,
        varied_candidates(NAME_EMAIL_ORDER, column, pool, _filler),
        [(position, part, pool)],
    )
    n = 1000
    data = {c: [pinned[i]] * n for i, c in enumerate(NAME_EMAIL_ORDER)}
    table = text_table(**data)
    result = deliver(columns, table, tmp_path / "run", extras=VALIDATE)
    assert_delivered_clean(data[column], result.outputs[TABLE], column, text_spelling)
    assert leak_report(columns, tmp_path / "v", result.outputs[TABLE], table).passed


def test_at_c2_provider_practice_address_pipeline_delivers_no_own_row(tmp_path: Path) -> None:
    columns = fixed_columns("composite_provider", PROVIDER_ORDER)
    ns = group_namespace(columns, tmp_path, PROVIDER_ORDER)
    pinned = self_picking_tuple(
        KEY,
        ns,
        varied_candidates(PROVIDER_ORDER, "practice_address", PRACTICE, _filler),
        [(1, 2, PRACTICE)],
    )
    n = 500
    data = {c: [pinned[i]] * n for i, c in enumerate(PROVIDER_ORDER)}
    table = text_table(**data)
    result = deliver(columns, table, tmp_path / "run", extras=VALIDATE)
    assert_delivered_clean(
        data["practice_address"], result.outputs[TABLE], "practice_address", text_spelling
    )
    assert leak_report(columns, tmp_path / "v", result.outputs[TABLE], table).passed


# -- AT-C3 -----------------------------------------------------------------------------------------


def test_at_c3_email_is_built_from_the_delivered_names_and_allowed_picks_keep_their_bytes() -> None:
    first_pool = stock_pool("person_first_name", KEY, NS)
    last_pool = stock_pool("person_last_name", KEY, NS)
    pinned = self_picking_tuple(
        KEY,
        NS,
        varied_candidates(NAME_EMAIL_ORDER, "first_name", first_pool, _filler),
        [(1, 0, first_pool)],
    )
    data = [pinned] * 3 + [
        (f"e{i}", first_pool[(37 * i) % len(first_pool)], last_pool[(91 * i) % len(last_pool)])
        for i in range(300)
    ]
    out = run_generator(composite_name_email(coherent_namespace=NS), NAME_EMAIL_ORDER, data)
    redrawn = 0
    for i, row in enumerate(data):
        first = member_oracle(KEY, NS, row, 1, 0, first_pool)
        last = member_oracle(KEY, NS, row, 2, 1, last_pool)
        frame = tuple_frame(row)
        domains = COMPOSITE_DOMAIN_POOL_DEFAULT
        domain = domains[latent_word(KEY, NS, frame, 2) % len(domains)]
        assert (out["first_name"][i], out["last_name"][i]) == (first, last)
        assert out["email"][i] == COMPOSITE_EMAIL_FORMAT_DEFAULT.format(
            first=str(first).lower(), last=str(last).lower(), domain=domain
        )
        if first != first_pool[latent_word(KEY, NS, frame, 0) % len(first_pool)]:
            redrawn += 1
    assert redrawn >= 3


# -- AT-C4 and AT-C7 -------------------------------------------------------------------------------

BUNDLE_TWO_STATES = [
    {"column": "a", "provider": "address_state"},
    {"column": "b", "provider": "address_state"},
    {"column": "c", "provider": "person_last_name"},
]
ORDER_ABC = ("a", "b", "c")


def _two_state_fixture() -> tuple[tuple[Any, ...], list[Sequence[Any]]]:
    pool_a = stock_pool("address_state", KEY, NS + "#0")
    pool_b = stock_pool("address_state", KEY, NS + "#1")
    lasts = stock_pool("person_last_name", KEY, NS + "#2")
    states_a, states_b = sorted(set(pool_a)), sorted(set(pool_b))
    candidates = ((a, b, last) for last in lasts[:400] for a in states_a for b in states_b)
    pinned = self_picking_tuple(KEY, NS, candidates, [(0, 0, pool_a), (1, 1, pool_b)])
    others = [("Texas", "Ohio", f"L{i}") for i in range(8)]
    return pinned, [pinned] * 4 + others


def test_at_c7_the_second_draw_follows_the_own_value_oracle_on_two_members_at_once() -> None:
    pinned, data = _two_state_fixture()
    pools = [stock_pool("address_state", KEY, NS + f"#{s}") for s in (0, 1)]
    out = run_generator(
        composite_custom(coherent_namespace=NS, bundle=BUNDLE_TWO_STATES), ORDER_ABC, data
    )
    for s, column in enumerate(("a", "b")):
        for i, row in enumerate(data):
            assert out[column][i] == member_oracle(KEY, NS, row, s, s, pools[s])
    assert out["a"][0] != pinned[0] and out["b"][0] != pinned[1]
    frame = tuple_frame(pinned)
    allowed = [v for v in pools[0] if v != pinned[0]]
    assert out["a"][0] == allowed[latent_word(KEY, NS + OWN_SUFFIX, frame, 0) % len(allowed)]


def test_at_c4_each_framed_row_derives_once_and_each_redrawn_row_derives_once_for_both_members(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, data = _two_state_fixture()
    pools = [stock_pool("address_state", KEY, NS + f"#{s}") for s in (0, 1)]
    calls: list[str] = []
    real = frames_module.derive

    def counting(seed: bytes, namespace: str, frame: bytes) -> bytes:
        calls.append(namespace)
        return real(seed, namespace, frame)

    monkeypatch.setattr(frames_module, "derive", counting)
    generator = composite_custom(coherent_namespace=NS, bundle=BUNDLE_TWO_STATES)
    run_generator(generator, ORDER_ABC, data)
    self_rows = sum(
        any(
            pools[s][latent_word(KEY, NS, tuple_frame(row), s) % len(pools[s])] == row[s]
            for s in (0, 1)
        )
        for row in data
    )
    assert Counter(calls) == {NS: len(data), NS + OWN_SUFFIX: self_rows}
    assert self_rows >= 4


def test_at_c4_the_bundle_is_a_function_of_the_tuple_alone() -> None:
    first_pool = stock_pool("person_first_name", KEY, NS)
    data = [
        (f"e{i % 7}", first_pool[(13 * i) % len(first_pool)], f"Last{i % 5}") for i in range(60)
    ]
    generator = composite_name_email(coherent_namespace=NS)
    base = run_generator(generator, NAME_EMAIL_ORDER, data)
    by_tuple = {t: tuple(base[c][i] for c in NAME_EMAIL_ORDER) for i, t in enumerate(data)}
    order = list(reversed(range(len(data))))
    shuffled = run_generator(generator, NAME_EMAIL_ORDER, [data[i] for i in order])
    for pos, i in enumerate(order):
        assert tuple(shuffled[c][pos] for c in NAME_EMAIL_ORDER) == by_tuple[data[i]]
    assert run_generator(generator, NAME_EMAIL_ORDER, data) == base
    # Two frames that repeat a member and differ in a companion each follow their own latent.
    pair = [("e1", first_pool[0], "Smith"), ("e1", first_pool[0], "Jones")]
    out = run_generator(generator, NAME_EMAIL_ORDER, pair)
    for i, row in enumerate(pair):
        assert out["first_name"][i] == member_oracle(KEY, NS, row, 1, 0, first_pool)


def test_at_c4_the_pipeline_keeps_a_null_member_and_ignores_the_job_seed(tmp_path: Path) -> None:
    columns = custom_columns(BUNDLE_STATE_FIRST, ("a", "b"))
    ns = group_namespace(columns, tmp_path, ("a", "b"))
    states = stock_pool("address_state", KEY, ns + "#0")
    firsts = stock_pool("person_first_name", KEY, ns + "#1")
    pinned = self_picking_tuple(
        KEY, ns, varied_candidates(("a", "b"), "a", states, _filler), [(0, 0, states)]
    )
    a = [pinned[0], pinned[0], None, "Texas"]
    b = [pinned[1], None, firsts[0], firsts[1]]
    result = deliver(columns, text_table(a=a, b=b), tmp_path / "r1")
    out_a, out_b = delivered_column(result, "a"), delivered_column(result, "b")
    assert (out_a[2], out_b[1]) == (None, None)
    assert out_a[0] != pinned[0] and out_a[1] != pinned[0] and out_a[3] != "Texas"
    assert out_a[0] == member_oracle(KEY, ns, (a[0], b[0]), 0, 0, states)
    assert out_a[1] == member_oracle(KEY, ns, (a[1], None), 0, 0, states)
    other_seed = deliver(
        columns, text_table(a=a, b=b), tmp_path / "r2", extras={"global_settings": {"seed": 99}}
    )
    assert rows(other_seed) == rows(result)


BUNDLE_UNSORTED = [
    {"column": "z", "provider": "person_first_name"},
    {"column": "a", "provider": "address_state"},
]


def test_at_c4_an_unsorted_bundle_gives_each_column_its_own_slot_and_no_own_value() -> None:
    """Slot 0 is column `z`, slot 1 is column `a`; the outputs are sorted (`a`, `z`)."""
    pool_z = stock_pool("person_first_name", KEY, NS + "#0")
    pool_a = stock_pool("address_state", KEY, NS + "#1")
    order = ("z", "a")
    self_z = self_picking_tuple(
        KEY, NS, varied_candidates(order, "z", pool_z, _filler), [(0, 0, pool_z)]
    )
    self_a = self_picking_tuple(
        KEY, NS, varied_candidates(order, "a", pool_a, _filler), [(1, 1, pool_a)]
    )
    data = [self_z, self_a, self_z, ("Zq-first", "Texas")]
    out = run_generator(
        composite_custom(coherent_namespace=NS, bundle=BUNDLE_UNSORTED), order, data
    )
    for i, row in enumerate(data):
        assert out["z"][i] == member_oracle(KEY, NS, row, 0, 0, pool_z)
        assert out["a"][i] == member_oracle(KEY, NS, row, 1, 1, pool_a)
        assert out["z"][i] != row[0] and out["a"][i] != row[1]
    assert set(out["a"]) <= set(pool_a)


def test_at_c4_masking_a_person_with_the_sex_field_is_refused_before_any_draw(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sex pick would replace the keyed first name, so masking never takes optional fields."""
    calls: list[str] = []
    real = frames_module.derive

    def counting(seed: bytes, namespace: str, frame: bytes) -> bytes:
        calls.append(namespace)
        return real(seed, namespace, frame)

    monkeypatch.setattr(frames_module, "derive", counting)
    generator = composite_person(coherent_namespace=NS, optional_fields=frozenset({"sex", "age"}))
    row = ("1990-01-01", "e@x.test", "Ann", "Lee")
    with pytest.raises(CompositeError) as info:
        run_generator(generator, PERSON_ORDER, [row])
    assert info.value.code == reasons.plan.DETERMINISTIC_REQUIRES_SOURCE_AND_SEED
    assert calls == []
    assert "Ann" not in str(info.value)


# -- AT-C5 -----------------------------------------------------------------------------------------


class _FixedAdapter:
    """A poolable slot provider whose pool holds only the values it is given."""

    backend_type = "stub"
    backend_version = "cover/v1"

    def __init__(self, values: list[str]) -> None:
        self._values = values

    def generate_batch(self, provider: str, *, spec: Any, count: int) -> list[str]:
        return [self._values[i % len(self._values)] for i in range(count)]

    def generate(self, provider: str, *, spec: Any, source_value: bytes | None = None) -> str:
        return self._values[0]


def _one_slot_refusal(values: list[str], cell: str) -> GenerationError:
    base = get_default_registry()
    caps = base.get_capabilities("person_first_name").model_copy(update={"provider": "fixed_slot"})
    registry = base.override("fixed_slot", _FixedAdapter(values), caps)
    bundle = [
        {"column": "a", "provider": "fixed_slot"},
        {"column": "b", "provider": "person_first_name"},
    ]
    generator = composite_custom(coherent_namespace=NS, bundle=bundle, registry=registry)
    with pytest.raises(GenerationError) as info:
        run_generator(generator, ("a", "b"), [(cell, "Zed")])
    return info.value


def test_at_c5_a_slot_with_one_value_refuses_without_naming_a_value() -> None:
    error = _one_slot_refusal(["only-value"], "only-value")
    assert error.code == reasons.runtime.OWN_VALUE_NO_ALTERNATIVE
    assert "only-value" not in str(error) and "Zed" not in str(error)
    assert error.__cause__ is None and error.__context__ is None


def test_at_c5_a_slot_with_two_values_and_a_source_in_either_refuses() -> None:
    for cell in ("left-value", "right-value"):
        error = _one_slot_refusal(["left-value", "right-value"], cell)
        assert error.code == reasons.runtime.OWN_VALUE_FORCED_SWAP
        assert cell not in str(error) and "Zed" not in str(error)
        assert error.__cause__ is None and error.__context__ is None


# -- AT-C6 -----------------------------------------------------------------------------------------


def test_at_c6_a_grouped_address_keeps_its_locality_and_redraws_a_self_picked_street(
    tmp_path: Path,
) -> None:
    columns = group_columns("composite_address", keep=False)
    order = ("city", "state", "street_address", "zip")
    ns = group_namespace(columns, tmp_path, order)
    streets = stock_pool("address_street", KEY, ns)

    def filler(column: str, j: int) -> str:
        return {"city": f"Town{j}", "state": "TX", "zip": f"{10000 + j}"}[column]

    pinned = self_picking_tuple(
        KEY, ns, varied_candidates(order, "street_address", streets, filler), [(2, 0, streets)]
    )
    n = 40
    table = source_table([pinned[0]] * n, [pinned[1]] * n, [pinned[3]] * n, streets=[pinned[2]] * n)
    result = deliver(columns, table, tmp_path / "run", extras=VALIDATE)
    memo = CandidateMemo(locality(), keep=False).get(pinned[1], pinned[0], pinned[3])
    frame = tuple_frame(pinned)
    city, state, zip_ = load_locality_table()[
        int(memo.rows(latent_word(KEY, ns, frame, 1) % memo.size))
    ]
    street = member_oracle(KEY, ns, pinned, 2, 0, streets)
    assert street != pinned[2]
    assert all(
        (r["city"], r["state"], r["street_address"], r["zip"]) == (city, state, street, zip_)
        for r in rows(result)
    )
    assert leak_report(columns, tmp_path / "v", result.outputs[TABLE], table).passed


# -- AT-C8 -----------------------------------------------------------------------------------------


def test_at_c8_the_generation_path_keeps_its_first_picks_and_makes_no_second_draw(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    real = frames_module.derive

    def counting(seed: bytes, namespace: str, frame: bytes) -> bytes:
        calls.append(namespace)
        return real(seed, namespace, frame)

    monkeypatch.setattr(frames_module, "derive", counting)
    source = pd.Series(["Texas", "Ohio", "Maine", "Utah", "Iowa", "Idaho"] * 20, dtype=object)
    generator = composite_custom(coherent_namespace=NS, bundle=BUNDLE_STATE_FIRST)
    out = generator.generate_bundle(_spec(), len(source), deterministic=True, source=source)
    pools = [
        stock_pool("address_state", KEY, NS + "#0"),
        stock_pool("person_first_name", KEY, NS + "#1"),
    ]
    for i, value in enumerate(source):
        frame = faker_key_bytes(value)
        for s, column in enumerate(("a", "b")):
            assert out[column][i] == pools[s][latent_word(KEY, NS, frame, s) % len(pools[s])]
    assert Counter(calls) == {NS: len(source)}


# -- AT-C9 -----------------------------------------------------------------------------------------


def test_at_c9_the_sequential_route_delivers_the_whole_frame_bytes(tmp_path: Path) -> None:
    columns = custom_columns(
        [
            {"column": "a", "provider": "person_first_name"},
            {"column": "b", "provider": "person_last_name"},
        ],
        ("a", "b"),
    )
    firsts = stock_pool("person_first_name", KEY, NS)
    table = text_table(a=[firsts[i] for i in range(40)], b=[f"Surname{i}" for i in range(40)])
    whole = deliver(columns, table, tmp_path / "w")
    sequential = deliver(columns, table, tmp_path / "s", route="sequential")
    for column in ("a", "b"):
        assert delivered_column(sequential, column) == delivered_column(whole, column)


def test_at_c9_forced_chunking_and_out_of_core_refuse_a_composite(tmp_path: Path) -> None:
    columns = fixed_columns("composite_name_email", NAME_EMAIL_ORDER)
    config = PipelineConfig.model_validate(raw_config(columns, tmp_path)).model_dump()
    with pytest.raises(PlanCompileError) as chunked:
        check_chunked_compatibility(config, table=TABLE, registry=get_default_registry())
    assert chunked.value.code == "strategy_not_chunk_safe"
    table = text_table(first_name=["a"], last_name=["b"], email=["c"])
    with pytest.raises(Exception, match="out_of_core_non_scalar_work_unsupported"):
        deliver(
            columns,
            table,
            tmp_path / "o",
            route="sequential",
            post_validation=False,
            execution_mode="out_of_core",
        )


# -- AT-C11: a head outside its group, its sources still read ----------------------------------------

LONE_SETTINGS = {"global_settings": {"seed": 7, **UNDECLARED_ON_PURPOSE_SETTINGS}}


def _lone(provider: str, name: str, *rest: str) -> list[dict[str, Any]]:
    """The head column, then every other source column declared `passthrough` (a run needs each
    source column declared; the composite still writes the ones its provider outputs)."""
    head = {"name": name, "dtype": "string", "strategy": "faker", "provider": provider}
    return [head, *({"name": r, "dtype": "string", "strategy": "passthrough"} for r in rest)]


def test_at_c11_a_lone_name_email_head_redraws_an_off_group_last_name(tmp_path: Path) -> None:
    columns = _lone("composite_name_email", "first_name", "last_name", "email")
    ns = group_namespace(columns, tmp_path, ("first_name",), **LONE_SETTINGS)
    lasts = stock_pool("person_last_name", KEY, ns)
    firsts = [f"Zq{i}" for i in range(60)]
    own_last = [lasts[latent_word(KEY, ns, tuple_frame((f,)), 1) % len(lasts)] for f in firsts]
    table = text_table(
        first_name=firsts, last_name=own_last, email=[f"old{i}@x.test" for i in range(60)]
    )
    result = deliver(columns, table, tmp_path / "run", extras=LONE_SETTINGS)
    delivered = delivered_column(result, "last_name")
    for i, f in enumerate(firsts):
        assert delivered[i] != own_last[i]
        assert delivered[i] == member_oracle(KEY, ns, (f,), 0, 1, lasts, cell=own_last[i])


def test_at_c11_a_custom_slot_outside_the_group_redraws_its_own_source(tmp_path: Path) -> None:
    bundle = [
        {"column": "a", "provider": "person_first_name"},
        {"column": "b", "provider": "person_last_name"},
        {"column": "c", "provider": "person_first_name"},
    ]
    columns = custom_columns(bundle, ("a", "b"))
    columns.append({"name": "c", "dtype": "string", "strategy": "passthrough"})
    ns = group_namespace(columns, tmp_path, ("a", "b"), **LONE_SETTINGS)
    pool_c = stock_pool("person_first_name", KEY, ns + "#2")
    a = [f"Ax{i}" for i in range(60)]
    b = [f"Bx{i}" for i in range(60)]
    c = [
        pool_c[latent_word(KEY, ns, tuple_frame((x, y)), 2) % len(pool_c)]
        for x, y in zip(a, b, strict=True)
    ]
    result = deliver(columns, text_table(a=a, b=b, c=c), tmp_path / "run", extras=LONE_SETTINGS)
    delivered = delivered_column(result, "c")
    for i in range(60):
        assert delivered[i] != c[i]
        assert delivered[i] == member_oracle(KEY, ns, (a[i], b[i]), 0, 2, pool_c, cell=c[i])


def test_at_c11_a_lone_address_head_reads_every_off_group_source(tmp_path: Path) -> None:
    columns = _lone("composite_address", "city", "state", "zip", "street_address")
    ns = group_namespace(columns, tmp_path, ("city",), **LONE_SETTINGS)
    streets = stock_pool("address_street", KEY, ns)
    memo = CandidateMemo(locality(), keep=False)
    pinned_rows: list[tuple[str, str, str]] = []
    for city, state, zip_ in load_locality_table():
        w = latent_word(KEY, ns, tuple_frame((city,)), 1)
        full, part = memo.get(state, city, zip_), memo.get(None, city, None)
        # A row where the full source map and the city alone pick different localities.
        if int(full.rows(w % full.size)) != int(part.rows(w % part.size)):
            pinned_rows.append((city, state, zip_))
        if len(pinned_rows) == 40:
            break
    assert len(pinned_rows) == 40
    own_street = [
        streets[latent_word(KEY, ns, tuple_frame((c,)), 0) % len(streets)]
        for c, _, _ in pinned_rows
    ]
    table = pa.table(
        {
            "rid": pa.array([f"r{i:05d}" for i in range(40)]),
            "city": pa.array([r[0] for r in pinned_rows]),
            "state": pa.array([r[1] for r in pinned_rows]),
            "zip": pa.array([r[2] for r in pinned_rows]),
            "street_address": pa.array(own_street),
        }
    )
    got = rows(deliver(columns, table, tmp_path / "run", extras=LONE_SETTINGS))
    for i, (city, state, zip_) in enumerate(pinned_rows):
        full = memo.get(state, city, zip_)
        index = int(full.rows(latent_word(KEY, ns, tuple_frame((city,)), 1) % full.size))
        want = load_locality_table()[index]
        assert (got[i]["city"], got[i]["state"], got[i]["zip"]) == tuple(want)
        assert got[i]["street_address"] != own_street[i]
        assert got[i]["street_address"] == member_oracle(
            KEY, ns, (city,), 0, 0, streets, cell=own_street[i]
        )


@pytest.mark.parametrize("missing", ["last_name", "email"])
def test_at_c11_a_missing_off_group_output_refuses_before_any_draw(
    missing: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The handler reads every output's source before the draw; a run cannot reach this because it
    declares every column, so the handler is called on a frame that lacks one."""
    calls: list[int] = []
    real = CompositeNameEmail.generate_bundle

    def spy(self: CompositeNameEmail, *args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(CompositeNameEmail, "generate_bundle", spy)
    node = WorkNode(
        table=TABLE,
        columns=("first_name",),
        kind="composite",
        strategy="faker",
        provider="composite_name_email",
        plan_slice=column_seed("composite_name_email"),
    )
    ctx = SimpleNamespace(
        namespace_registry=SimpleNamespace(for_column=lambda _table, _columns: NS),
        registry=get_default_registry(),
        mask_key=KEY,
        current_operation=None,
        source_schemas={},
    )
    frame = pd.DataFrame({"first_name": ["a"], "last_name": ["b"], "email": ["c"]}).drop(
        columns=[missing]
    )
    before = frame.copy()
    with pytest.raises(ExecutionError) as info:
        CompositeHandler().run(frame, node, ctx)  # type: ignore[arg-type]
    assert info.value.code == reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING
    assert calls == []
    assert frame.equals(before)
