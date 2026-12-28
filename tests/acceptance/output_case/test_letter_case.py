"""`letter_case` on a masked `faker` column: refusals, the own-value rule, counting, routes, keys."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import RunTuning, reasons, write_fixed_width
from decoy_engine.config import FixedWidthLayout
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.contracts.letter_case import LETTER_CASES, apply_letter_case
from decoy_engine.errors import DecoyError, FixedWidthWriteError
from decoy_engine.execution import run_pipeline
from decoy_engine.execution.native._index_ext import reference_index_derivation
from decoy_engine.execution.native.draw._faker_array import sample_faker_array
from decoy_engine.generation.pool import PoolBuilder
from decoy_engine.internal.cell_text import fold_text
from decoy_engine.plan import compile_plan, run_config_only_checks
from decoy_engine.profile import Profile
from decoy_engine.providers_v2 import ProviderRegistry, get_default_registry
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.no_own_value._cases import CANDIDATE_KEYS, run_handler
from tests.acceptance.output_case import _job

POOL = 20


def _cased(word: str, pool_size: int = POOL, **config: Any) -> dict[str, Any]:
    return {"provider_config": {"letter_case": word, **config}, "pool_size": pool_size}


def _data(**columns: list[Any]) -> pa.Table:
    return pa.table({name: pa.array(values, pa.string()) for name, values in columns.items()})


# -- refusals -------------------------------------------------------------------------------------


def _nested(strategy: str, word: str, rules: bool = True) -> dict[str, Any]:
    child = {"strategy": strategy, "strategy_config": {"letter_case": word}}
    config: dict[str, Any] = (
        {"rules": [{"target": "$.a", **child}]} if rules else {"target": "$.a", **child}
    )
    return {
        "name": "c",
        "strategy": "nested",
        "provider": "person_last_name",
        "provider_config": config,
        "namespace": "doc",
    }


def _with(word: Any, provider: str = "person_last_name", **config: Any) -> dict[str, Any]:
    return _job.faker("c", provider, provider_config={"letter_case": word, **config})


_INVALID, _UNSUPPORTED = "letter_case_invalid", "letter_case_unsupported"
_OWN_KEY = "provider_config.letter_case"
_CHILD_KEY = "provider_config.strategy_config.letter_case"
_RULE_KEY = "provider_config.rules.0.strategy_config.letter_case"
_GROUP = [
    {**_with("upper"), "coherent_with": ["d"], "namespace": "g"},
    _job.faker("d", "person_last_name", coherent_with=["c"], namespace="g"),
]
_REFUSALS: dict[str, tuple[list[dict[str, Any]], str, str]] = {
    **{
        f"value {value!r}": ([_with(value)], _INVALID, _OWN_KEY)
        for value in ("Upper", "UPPER ", "capital-secret", "", None, 1, ["upper"])
    },
    **{
        f"provider {provider}": ([_with("upper", provider)], _UNSUPPORTED, _OWN_KEY)
        for provider in (
            "uuid",
            "synthetic_ssn",
            "person_phone",
            "person_dob",
            "address_full",
            "address_zip",
        )
    },
    "provider random_choice": (
        [_with("upper", "random_choice", elements=["a", "b"])],
        _UNSUPPORTED,
        _OWN_KEY,
    ),
    **{
        f"strategy {strategy}": (
            [
                {
                    "name": "c",
                    "strategy": strategy,
                    "namespace": "n",
                    "provider_config": {"letter_case": "upper"},
                }
            ],
            _UNSUPPORTED,
            _OWN_KEY,
        )
        for strategy in ("hash", "redact", "passthrough")
    },
    "nested hash child": ([_nested("hash", "upper", rules=False)], _UNSUPPORTED, _CHILD_KEY),
    "nested rule hash child": ([_nested("hash", "upper")], _UNSUPPORTED, _RULE_KEY),
    "nested child value": ([_nested("faker", "Upper", rules=False)], _INVALID, _CHILD_KEY),
    "nested rule value": ([_nested("faker", "Upper")], _INVALID, _RULE_KEY),
    "coherent group": (_GROUP, _UNSUPPORTED, _OWN_KEY),
}


@pytest.mark.parametrize("entry", ["validate", "compile", "run"])
@pytest.mark.parametrize("case", sorted(_REFUSALS))
def test_a_setting_without_a_meaning_is_refused(case: str, entry: str, tmp_path: Path) -> None:
    columns, code, key = _REFUSALS[case]
    cfg = _job.config(tmp_path, {"t": columns})
    with pytest.raises(DecoyError) as caught:
        if entry == "validate":
            run_config_only_checks(cfg)
        elif entry == "compile":
            no_data = Profile(1, (), (), "2026-01-01T00:00:00Z", "test", None)
            compile_plan(cfg, no_data, decoy_engine_version="x", sources=NO_SOURCES)
        else:
            # No source is supplied or on disk: the refusal is met before any is read.
            run_pipeline(cfg, None, engine_version="x", key_provider=THROWAWAY_KEY_PROVIDER)
    assert caught.value.code == code
    assert caught.value.path.replace("[0]", ".0") == f"tables.t.columns.c.{key}"
    assert "capital-secret" not in str(caught.value)
    assert not (tmp_path / "t_out.parquet").exists()


# -- the own-value rule ---------------------------------------------------------------------------


def _pool_names(word: str, size: int) -> list[str]:
    """The values of a `person_last_name` column's own pool, read off its deliveries."""
    seen = run_handler(
        pd.Series([f"q{i}" for i in range(40 * size)]),
        "person_last_name",
        {"letter_case": word, "pool_size": size},
        CANDIDATE_KEYS[0],
    )
    return sorted(set(seen))


def _spelled(names: list[str]) -> list[str]:
    return list(dict.fromkeys([*names, *map(str.upper, names), *map(str.lower, names)]))


def _assert_never_own(source: list[str], out: list[str], word: str) -> None:
    for cell, value in zip(source, out, strict=True):
        assert value == apply_letter_case(value, word)
        assert value not in (cell, apply_letter_case(cell, word))
        assert fold_text(value) != fold_text(cell)


@pytest.mark.parametrize("word", LETTER_CASES)
def test_no_fake_is_the_source_in_any_case_under_reuse(word: str) -> None:
    source = _spelled(_pool_names(word, POOL))
    for key in CANDIDATE_KEYS[:25]:
        config = {"letter_case": word, "pool_size": POOL}
        out = run_handler(pd.Series(source), "person_last_name", config, key).tolist()
        _assert_never_own(source, out, word)
        built = PoolBuilder(get_default_registry()).build(
            "person_last_name", size=POOL, job_seed=b"\x01" * 8, config={"letter_case": word}
        )
        native = sample_faker_array(
            pa.array(source, pa.string()),
            pool=built,
            namespace="ns",
            mask_key=key,
            index_kernel=reference_index_derivation(),
            native_threads=1,
        )
        _assert_never_own(source, native.to_pylist(), word)


@pytest.mark.parametrize("mode", ["unique", "match_source_cardinality"])
@pytest.mark.parametrize("word", LETTER_CASES)
def test_no_fake_is_the_source_in_any_case_under_a_set_mode(
    word: str, mode: str, tmp_path: Path
) -> None:
    names = _pool_names(word, 60)
    forms: list[Callable[[str], str]] = [str, str.upper, str.lower]
    source = [forms[i % 3](name) for i, name in enumerate(names)]
    column = _job.faker("c", "person_last_name", cardinality_mode=mode, **_cased(word, 200))
    cfg = _job.config(tmp_path, {"t": [column]})
    out = _job.deliver(cfg, {"t": _data(c=source)})["c"]
    _assert_never_own(source, out, word)
    assert len(set(out)) == len(set(source))


# -- the same draw, on the cased values -----------------------------------------------------------


@pytest.mark.parametrize("word", LETTER_CASES)
def test_the_output_is_the_cased_form_of_the_output_without_it(word: str, tmp_path: Path) -> None:
    source = [f"person {i}" for i in range(200)] + [None]
    plain = _job.faker("c", "person_name", pool_size=500)
    out = {}
    for name, column in (("plain", plain), ("cased", {**plain, **_cased(word, 500)})):
        cfg = _job.config(tmp_path / name, {"t": [column]})
        out[name] = _job.deliver(cfg, {"t": _data(c=source)})["c"]
    want = [None if v is None else apply_letter_case(v, word) for v in out["plain"]]
    assert out["cased"] == want


class _Listed:
    """A rebound built-in provider whose pool cycles over a fixed list."""

    backend_type = "faker"
    backend_version = "listed"

    def __init__(self, values: list[Any]) -> None:
        self.values = values
        self.extras: list[dict[str, Any]] = []

    def generate(self, provider: str, *, spec: Any, source_value: bytes | None = None) -> Any:
        return self.values[0]

    def generate_batch(self, provider: str, *, spec: Any, count: int) -> list[Any]:
        self.extras.append(dict(spec.extra))
        return [self.values[i % len(self.values)] for i in range(count)]


def _listed(values: list[Any]) -> tuple[ProviderRegistry, _Listed]:
    default = get_default_registry()
    adapter = _Listed(values)
    caps = default.get_capabilities("person_last_name")
    return default.override("person_last_name", adapter, caps), adapter


def test_the_word_reaches_no_provider_and_no_pool_seed() -> None:
    registry, adapter = _listed(["Ann", "Bob"])
    builder = PoolBuilder(registry)
    job = {"size": 2, "job_seed": b"\x01" * 8, "namespace": "n"}
    plain = builder.identity_for("person_last_name", config={}, **job)
    cased = builder.identity_for("person_last_name", config={"letter_case": "upper"}, **job)
    built = builder.build("person_last_name", config={"letter_case": "upper"}, **job)
    assert adapter.extras == [{}]
    assert built.identity == cased
    assert (cased[3], cased != plain) == (plain[3], True)
    assert built.values.tolist() == ["ANN", "BOB"]


MERGING = ["Ali", "ALI", "Bo", "BO", "Cy"]


@pytest.mark.parametrize("mode", ["unique", "match_source_cardinality", "scale_source_cardinality"])
def test_fakes_that_become_one_count_once(mode: str, tmp_path: Path) -> None:
    registry, _ = _listed(MERGING)
    source = _data(c=["p", "q", "r", "s"])
    base = _job.faker("c", "person_last_name", cardinality_mode=mode, pool_size=5)
    if mode == "scale_source_cardinality":
        base["scale"] = 1.0
    plain = _job.config(tmp_path / "plain", {"t": [base]})
    assert len(set(_job.deliver(plain, {"t": source}, registry=registry)["c"])) == 4
    cased = _job.config(tmp_path / "cased", {"t": [{**base, **_cased("upper", 5)}]})
    with pytest.raises(DecoyError) as caught:
        _job.run(cased, {"t": source}, registry=registry)
    assert caught.value.code == reasons.runtime.UNIQUENESS_IMPOSSIBLE


def test_a_rebound_provider_that_returns_no_text_is_refused(tmp_path: Path) -> None:
    registry, _ = _listed([41, 42, 43])
    cfg = _job.config(tmp_path, {"t": [_job.faker("c", "person_last_name", **_cased("upper", 3))]})
    with pytest.raises(DecoyError) as caught:
        _job.run(cfg, {"t": _data(c=["p"])}, registry=registry)
    assert caught.value.code == reasons.runtime.LETTER_CASE_REQUIRES_TEXT
    assert "41" not in str(caught.value)


def test_a_cased_value_wider_than_its_fixed_width_column_publishes_nothing(tmp_path: Path) -> None:
    registry, _ = _listed(["Strau\u00df", "Stra\u00dfe"])
    cfg = _job.config(tmp_path, {"t": [_job.faker("c", "person_last_name", **_cased("upper", 2))]})
    out = _job.deliver(cfg, {"t": _data(c=["p", "q"])}, registry=registry)
    layout = FixedWidthLayout(columns=[{"name": "c", "start": 0, "width": 6}])
    with pytest.raises(FixedWidthWriteError):
        write_fixed_width(pd.DataFrame(out), layout, str(tmp_path / "out.txt"))
    assert not (tmp_path / "out.txt").exists()


# -- one answer on every route --------------------------------------------------------------------

_ROUTE_COLUMNS = [
    _job.faker("last", "person_last_name", **_cased("upper", 40)),
    _job.faker("street", "address_street", **_cased("title", 40)),
    _job.faker("note", "lorem_text", **_cased("sentence", 40)),
    _job.faker("mail", "person_email", **_cased("lower", 40)),
]
_NESTED = {**_nested("faker", "upper"), "name": "doc"}
_CHUNKS: dict[str, Any] = {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 70}
_ROUTES: dict[str, dict[str, Any]] = {
    "full": {"execution_mode": "full_frame", "auto_chunk": False},
    "pandas_chunks": {**_CHUNKS, "tuning": RunTuning(chunked_dispatcher=False)},
    "dispatcher_chunks": _CHUNKS,
    "sequential": {"execution_mode": "sequential"},
    "out_of_core": {"execution_mode": "out_of_core"},
}


def test_every_route_delivers_the_same_cased_values(tmp_path: Path) -> None:
    source = [None if i % 11 == 3 else f"Source {i % 90}" for i in range(300)]
    table = _data(**{c["name"]: source for c in _ROUTE_COLUMNS})
    table = table.append_column("doc", _data(doc=[json.dumps({"a": v}) for v in source])["doc"])
    # A keyed relationship makes the job eligible for the sequential and out-of-core routes.
    key = {"name": "id", "strategy": "hash", "namespace": "id"}
    table = table.append_column("id", pa.array([f"k{i}" for i in range(300)], pa.string()))
    data = {"t": table, "u": table.select(["id"])}
    got = {}
    for name, how in _ROUTES.items():
        nested = [] if name == "out_of_core" else [_NESTED]  # no nested columns out of core
        cfg = _job.config(
            tmp_path / name,
            {"t": [key, *_ROUTE_COLUMNS, *nested], "u": [key]},
            [_link("fail", "t", "u", ("id",)) | {"namespace": "id"}],
        )
        source_table = data["t"] if nested else data["t"].drop_columns(["doc"])
        got[name] = _job.deliver(cfg, {**data, "t": source_table}, **how)
    for name, out in got.items():
        assert out == {column: got["full"][column] for column in out}, name
        assert len(out) >= len(_ROUTE_COLUMNS) + 1, name
    delivered = {c["name"]: got["full"][c["name"]] for c in _ROUTE_COLUMNS}
    delivered["doc"] = [json.loads(cell)["a"] for cell in got["full"]["doc"]]
    words = {c["name"]: c["provider_config"]["letter_case"] for c in _ROUTE_COLUMNS}
    for name, values in delivered.items():
        word = words.get(name, "upper")
        assert all(v is None or v == apply_letter_case(v, word) for v in values), name


# -- relationships --------------------------------------------------------------------------------


def _key(word: str | None, name: str = "k", **extra: Any) -> dict[str, Any]:
    column = _job.faker(name, "person_last_name", namespace="family", pool_size=60, **extra)
    column["cardinality_mode"] = "unique"
    if word is not None:
        column["provider_config"] = {"letter_case": word}
    return column


def _link(
    policy: str, parent: str = "p", child: str = "q", columns: Any = ("k",)
) -> dict[str, Any]:
    return {
        "parent": {"table": parent, "columns": list(columns)},
        "children": [{"table": child, "columns": list(columns)}],
        "orphan_policy": policy,
        "namespace": "family",
    }


_UP, _ANY = _key("upper"), _key(None)
_FOLLOWS = {"name": "k", "strategy": "from_parent"}
_CHILDREN = {"same_word": _key("upper"), "from_parent": _FOLLOWS}


@pytest.mark.parametrize("policy", ["preserve", "warn", "remap", "fail"])
@pytest.mark.parametrize("child", sorted(_CHILDREN))
def test_a_child_key_is_the_parents_cased_key(child: str, policy: str, tmp_path: Path) -> None:
    keys = [f"family {i}" for i in range(20)]
    orphans = [] if policy == "fail" else ["stray one", "stray two"]
    cfg = _job.config(
        tmp_path,
        {"p": [_key("upper")], "q": [_CHILDREN[child]]},
        [_link(policy)],
    )
    result = _job.run(cfg, {"p": _data(k=keys), "q": _data(k=[*keys, *orphans])})
    parent = _job.outputs(cfg, result, "p").column("k").to_pylist()
    out = _job.outputs(cfg, result, "q").column("k").to_pylist()
    assert parent == [v.upper() for v in parent]
    assert out[:20] == parent
    if policy == "remap":
        assert out[20:] == [v.upper() for v in out[20:]]
        assert set(out[20:]).isdisjoint({"STRAY ONE", "STRAY TWO"})
    else:
        assert out[20:] == orphans


def test_a_child_that_leaves_the_word_out_has_another_rule(tmp_path: Path) -> None:
    cfg = _job.config(tmp_path, {"p": [_UP], "q": [_ANY]}, [_link("preserve")])
    with pytest.raises(DecoyError) as caught:
        run_config_only_checks(cfg)
    assert caught.value.code == reasons.plan.RELATIONSHIP_CHILD_RULE_DIFFERS
    assert caught.value.path == "tables.q.columns.k.strategy"


def test_a_relationship_job_gives_the_same_keys_run_sequentially(tmp_path: Path) -> None:
    keys = [f"family {i}" for i in range(20)]
    data = {"p": _data(k=keys), "q": _data(k=[*keys, "stray"])}
    got = {}
    for name in ("full_frame", "sequential"):
        cfg = _job.config(tmp_path / name, {"p": [_UP], "q": [_FOLLOWS]}, [_link("remap")])
        result = _job.run(cfg, data, execution_mode=name)
        got[name] = [_job.outputs(cfg, result, t).column("k").to_pylist() for t in ("p", "q")]
    assert got["sequential"] == got["full_frame"]
    assert got["sequential"][1] == [v.upper() for v in got["sequential"][1]]


def test_a_self_reference_and_a_composite_key_are_cased(tmp_path: Path) -> None:
    self_cfg = _job.config(
        tmp_path / "self",
        {"p": [_key("upper"), _key("upper", "boss")]},
        [
            {
                "parent": {"table": "p", "columns": ["k"]},
                "children": [{"table": "p", "columns": ["boss"]}],
                "orphan_policy": "fail",
                "namespace": "family",
            }
        ],
    )
    keys = [f"f{i}" for i in range(8)]
    table = _data(k=keys, boss=keys[::-1])
    out = _job.deliver(self_cfg, {"p": table}, "p")
    assert out["boss"] == out["k"][::-1]
    assert out["k"] == [v.upper() for v in out["k"]]


_HASHED = {"name": "k", "strategy": "hash", "namespace": "family"}
_PRESERVE, _BOTH = [_link("preserve")], ("k", "j")
_LOW = _key("lower")
_CHAIN = {"p": [_UP], "q": [_FOLLOWS], "r": [_UP]}
# The tables, the links and the position of the refusal (None: accepted). Under `remap` the middle
# column of a chain draws the orphans by its own declaration, so a child word needs it there.
_PAIRS: dict[str, tuple[dict[str, Any], list[dict[str, Any]], str | None]] = {
    "another word": ({"p": [_UP], "q": [_key("lower")]}, _PRESERVE, "q.columns.k"),
    "plain parent": ({"p": [_ANY], "q": [_UP]}, _PRESERVE, "q.columns.k"),
    "hash parent": ({"p": [_HASHED], "q": [_UP]}, [_link("remap")], "q.columns.k"),
    "second key column": (
        {"p": [_UP, _key("upper", "j")], "q": [_UP, _key("lower", "j")]},
        [_link("preserve", columns=_BOTH)],
        "q.columns.j",
    ),
    "chain, held keys": (_CHAIN, [*_PRESERVE, _link("preserve", "q", "r")], None),
    "chain, remap": (_CHAIN, [*_PRESERVE, _link("remap", "q", "r")], "r.columns.k"),
    "two parents, two words": (
        {"p": [_UP], "q": [_LOW], "r": [_UP]},
        [_link("preserve", "p", "r"), _link("preserve", "q", "r")],
        "r.columns.k",
    ),
    "cycle, two words": (
        {"p": [_UP], "q": [_LOW]},
        [_link("preserve"), _link("preserve", "q", "p")],
        "q.columns.k",
    ),
}


@pytest.mark.parametrize("case", sorted(_PAIRS))
def test_a_child_word_is_the_one_its_values_come_from(case: str, tmp_path: Path) -> None:
    tables, links, refused_at = _PAIRS[case]
    cfg = _job.config(tmp_path, tables, links)
    if refused_at is None:
        run_config_only_checks(cfg)
        return
    with pytest.raises(DecoyError) as caught:
        run_config_only_checks(cfg)
    assert caught.value.code == reasons.plan.LETTER_CASE_RELATIONSHIP_DIFFERS
    assert caught.value.path == f"tables.{refused_at}.provider_config.letter_case"
