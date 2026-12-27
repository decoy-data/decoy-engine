"""OWN-VALUE-FOLD: a masked value is never the source value in another spelling of its letters.

The comparison is the canonical caseless match of the Unicode Standard 17.0, section 3.13.5 (D145),
with outer and repeated spaces ignored and one letter for the dotted and the dotless i. Expected
values come from `derive_index` and a plain list scan under `_plain`, a second spelling of that
comparison, never from the code under test.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import unicodedata2

from decoy_engine import RunTuning, reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.determinism import strategy_root
from decoy_engine.execution import run_pipeline
from decoy_engine.generation.composite import _locality, composite_custom
from decoy_engine.generation.pool import CardinalityMode, PoolSampler
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.generation.pool._own_value import OWN_SUFFIX, SlotSet
from decoy_engine.internal import own_value
from decoy_engine.internal.identical_rows import identical_rows
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.no_own_value._cases import (
    CANDIDATE_KEYS,
    COLUMN,
    NS,
    TABLE,
    member_oracle,
    real_pool,
    run_handler,
    scalar_first,
    self_picking_tuple,
    stock_pool,
    varied_candidates,
)
from tests.acceptance.no_own_value.test_composite import (
    CELLS,
    KEY,
    _filler,
    _pool,
    run_generator,
)
from tests.acceptance.no_own_value.test_composite import NS as GROUP_NS
from tests.acceptance.no_own_value.test_nested import _choice_rule, _deliver

M = CardinalityMode


def _plain(value: Any) -> str:
    """The test's own spelling of the comparison."""
    text = " ".join(str(value).split())
    folded = unicodedata2.normalize("NFD", text).casefold().replace("\u0131", "i")
    return unicodedata2.normalize("NFC", folded.replace("i̇", "i"))


def _own_rows(source: list[Any], delivered: list[Any]) -> list[tuple[Any, Any]]:
    return [
        (s, d)
        for s, d in zip(source, delivered, strict=True)
        if s is not None and d is not None and _plain(s) == _plain(d)
    ]


def _spellings(values: list[str]) -> list[str]:
    out = [*values]
    out += [v.upper() for v in values]
    out += [v.lower() for v in values]
    out += [f"  {v.upper()} " for v in values]
    return list(dict.fromkeys(out))


# -- F1, F2: the comparison ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "left,right",
    [
        ("RIVERA", "rivera"),
        ("RIVERA", "Rivera"),
        ("STRAUSS", "Strauß"),
        ("ΟΔΟΣ", "οδος"),
        ("οδοσ", "οδος"),
        ("KILIÇ", "K\u0131l\u0131ç"),
        ("İBRAHİM", "İbrahim"),
        ("IBRAHIM", "ibrah\u0131m"),
        ("Jos\u00e9", "Jose\u0301"),
        ("JOSE\u0301", "jos\u00e9"),
        ("\u1fb3\u0301", "\u03b1\u0301\u0345"),
        ("RIVERA   ", "rivera"),
        ("Van  Dyke", "van dyke"),
        ("I\u0307\u0301", "\u00ed"),
    ],
)
def test_f1_two_spellings_of_one_value_compare_equal(left: str, right: str) -> None:
    assert own_value.fold_text(left) == own_value.fold_text(right)
    assert own_value.canonical_key(left) == own_value.canonical_key(right)
    got = own_value.own_value_rows(
        pd.Series([left], dtype=object), pd.Series([right], dtype=object)
    )
    assert got.tolist() == [True]


@pytest.mark.parametrize(
    "left,right",
    [
        ("Jos\u00e9", "Jose"),
        ("O'Neill", "ONeill"),
        ("Smith-Jones", "Smith Jones"),
        ("Ann", "Anne"),
        ("VanDyke", "Van Dyke"),
    ],
)
def test_f1_accents_and_punctuation_keep_values_apart(left: str, right: str) -> None:
    assert own_value.fold_text(left) != own_value.fold_text(right)
    got = own_value.own_value_rows(
        pd.Series([left], dtype=object), pd.Series([right], dtype=object)
    )
    assert got.tolist() == [False]


def test_f1_a_lone_surrogate_folds_without_an_error() -> None:
    assert own_value.fold_text("A\ud800") == "a\ud800"


def test_f1_numbers_and_dates_compare_as_before() -> None:
    source = pd.Series(["1E1", "10", "nan", "2020-01-01"], dtype=object)
    drawn = pd.Series(["10.0", "11", "NaN", "2020-01-02"], dtype=object)
    assert own_value.own_value_rows(source, drawn).tolist() == [True, False, True, False]
    assert own_value.canonical_key("1E1") == 10.0


def _mapped_code_points() -> list[str]:
    """Every code point that upper, lower, title, casefold or a normal form changes. Any other
    code point is its own image under each map, so it cannot tell two spellings apart."""
    found = []
    for code in range(sys.maxunicode + 1):
        if 0xD800 <= code < 0xE000:
            continue
        c = chr(code)
        images = (
            c.upper(),
            c.lower(),
            c.title(),
            c.casefold(),
            unicodedata2.normalize("NFD", c),
            unicodedata2.normalize("NFC", c),
        )
        if any(image != c for image in images):
            found.append(c)
    return found


def test_f2_the_fold_is_stable_under_case_maps_and_itself() -> None:
    points = _mapped_code_points()
    assert len(points) > 4000
    broken = []
    for c in points:
        for text in (c, "a" + c, c + "b"):
            folded = own_value.fold_text(text)
            images = (folded, text.upper(), text.lower(), text.title())
            if any(own_value.fold_text(image) != folded for image in images):
                broken.append(ascii(text))
    assert not broken, broken[:10]


# -- F3, F4: the pooled draw -----------------------------------------------------------------------

SMALL = ["Rivera", "Lee", "Hunter", "Strauß", "İbrahim", "José", "Van Dyke", "Okafor"]
LARGE = [*SMALL, *(f"Name{chr(65 + i // 26)}{chr(65 + i % 26)}x" for i in range(90))]


def _sample(values: list, source: list, mode: M, key: bytes, scale: float = 1.0) -> list:
    return (
        PoolSampler()
        .sample(
            real_pool(values),
            len(source),
            mode=mode,
            seed=key,
            source=pd.Series(source, dtype=object),
            namespace=NS,
            deterministic=True,
            scale=scale,
            table=TABLE,
            column=COLUMN,
        )
        .tolist()
    )


@pytest.mark.parametrize("values", [SMALL, LARGE], ids=["pair_rules", "index"])
def test_f3_reuse_never_delivers_the_source_in_another_spelling(values: list[str]) -> None:
    source = _spellings(values[:8])
    for key in CANDIDATE_KEYS[:40]:
        got = _sample(values, source, M.REUSE, key)
        assert not _own_rows(source, got)


@pytest.mark.parametrize("values", [SMALL, LARGE], ids=["pair_rules", "index"])
@pytest.mark.parametrize("mode", [M.UNIQUE, M.MATCH_SOURCE_CARDINALITY])
def test_f3_one_to_one_modes_never_deliver_the_source(mode: M, values: list[str]) -> None:
    source = [v.upper() for v in SMALL]
    for key in CANDIDATE_KEYS[:40]:
        got = _sample(values, source, mode, key)
        assert not _own_rows(source, got)
        assert len(set(got)) == len(source)


@pytest.mark.parametrize("values", [SMALL, LARGE], ids=["pair_rules", "index"])
@pytest.mark.parametrize("scale", [1.0, 2.0])
def test_f3_scale_mode_never_delivers_the_source(scale: float, values: list[str]) -> None:
    source = [v.upper() for v in SMALL[:4]] * 3
    delivered = 0
    for key in CANDIDATE_KEYS[:40]:
        try:
            got = _sample(values, source, M.SCALE_SOURCE_CARDINALITY, key, scale)
        except GenerationError:
            continue
        delivered += 1
        assert not _own_rows(source, got)
    assert delivered


@pytest.mark.parametrize("values", [SMALL, LARGE], ids=["pair_rules", "index"])
def test_f4_an_allowed_first_pick_is_kept_and_a_redraw_is_the_scalar_one(
    values: list[str],
) -> None:
    source = [*_spellings(values[:8]), "Unlisted"]
    redrawn = 0
    for key in CANDIDATE_KEYS[:40]:
        expected = []
        for cell in source:
            first = values[scalar_first(key, NS, cell, len(values))]
            if _plain(first) != _plain(cell):
                expected.append(first)
                continue
            redrawn += first != cell
            allowed = [v for v in values if _plain(v) != _plain(cell)]
            expected.append(allowed[scalar_first(key, NS + OWN_SUFFIX, cell, len(allowed))])
        assert _sample(values, source, M.REUSE, key) == expected
    assert redrawn


# -- F5: every draw from a set ---------------------------------------------------------------------


def test_f5_random_choice_never_delivers_the_source_in_another_spelling() -> None:
    labels = ["Red", "Green", "Blue", "Gold"]
    source = pd.Series(_spellings(labels), dtype=object)
    for key in CANDIDATE_KEYS[:40]:
        got = run_handler(source, "random_choice", {"elements": labels}, key)
        assert not _own_rows(source.tolist(), got.tolist())


def test_f4_the_fixed_vector_of_the_compatibility_contract() -> None:
    root = strategy_root(hashlib.sha256(b"decoy-probe/v1").digest(), "faker")
    source = pd.Series(["green", "Green"], dtype=object)
    labels = ["Red", "Green", "Blue", "Gold"]
    got = run_handler(source, "random_choice", {"elements": labels}, root)
    assert got.tolist() == ["Gold", "Red"]


def test_f5_a_nested_choice_leaf_never_delivers_the_source(tmp_path: Path) -> None:
    labels = ["Paris", "Lima", "Oslo", "Quito", "Accra"]
    leaves = _spellings(labels)
    docs = [json.dumps({"city": v}) for v in leaves]
    for i in range(4):
        run = tmp_path / str(i)
        run.mkdir()
        out = _deliver([_choice_rule("city", labels)], docs, run, namespace=f"payload{i}")
        assert not _own_rows(leaves, [d["city"] for d in out])


@pytest.mark.parametrize("cell", sorted(set(CELLS) - {"person.dob"}))
def test_f5_a_composite_member_never_delivers_the_source_in_capitals(cell: str) -> None:
    make, order, column, part = CELLS[cell]
    pool = _pool(column)
    position = order.index(column)
    pinned = self_picking_tuple(
        KEY,
        GROUP_NS,
        varied_candidates(order, column, [v.upper() for v in pool], _filler),
        [(position, part, pool)],
        _plain,
    )
    delivered = run_generator(make(), order, [pinned] * 3)[column]
    assert not _own_rows([pinned[position]] * 3, delivered)
    expected = member_oracle(KEY, GROUP_NS, pinned, position, part, pool, _plain)
    assert delivered == [expected] * 3


def test_f5_a_custom_composite_slot_never_delivers_the_source_in_capitals() -> None:
    pool = stock_pool("address_state", KEY, GROUP_NS + "#0")
    order = ("a", "b")
    pinned = self_picking_tuple(
        KEY,
        GROUP_NS,
        varied_candidates(order, "a", [v.upper() for v in pool], lambda c, j: f"{c}-{j}"),
        [(0, 0, pool)],
        _plain,
    )
    bundle = [
        {"column": "a", "provider": "address_state"},
        {"column": "b", "provider": "person_email"},
    ]
    made = composite_custom(coherent_namespace=GROUP_NS, bundle=bundle)
    delivered = run_generator(made, order, [pinned] * 3)["a"]
    assert not _own_rows([pinned[0]] * 3, delivered)
    assert delivered == [member_oracle(KEY, GROUP_NS, pinned, 0, 0, pool, _plain)] * 3


# -- F6: sets that are small after folding ---------------------------------------------------------


def _refusal(values: list[str], source: list[str], mode: M = M.REUSE) -> GenerationError:
    with pytest.raises(GenerationError) as caught:
        _sample(values, source, mode, CANDIDATE_KEYS[0])
    text = str(caught.value)
    for cell in (*values, *source):
        assert f"'{cell}'" not in text and f'"{cell}"' not in text
    return caught.value


@pytest.mark.parametrize(
    "values,source",
    [(["M", "F"], ["m", "f"]), (["Yes", "yes", "No"], ["YES"])],
    ids=["two_labels", "three_spellings_of_two"],
)
def test_f6_two_values_over_one_of_them_is_a_forced_swap(
    values: list[str], source: list[str]
) -> None:
    assert _refusal(values, source).code == reasons.runtime.OWN_VALUE_FORCED_SWAP


def test_f6_one_value_in_three_spellings_has_no_alternative() -> None:
    error = _refusal(["Ann", "ANN", "ann"], ["x"])
    assert error.code == reasons.runtime.OWN_VALUE_NO_ALTERNATIVE


def test_f6_more_spellings_of_one_name_than_other_values_is_refused() -> None:
    pool = ["Rivera", "Lee", "Hunter"]
    error = _refusal(pool, ["RIVERA", "rivera", "Rivera"], M.UNIQUE)
    assert error.code == reasons.runtime.UNIQUENESS_IMPOSSIBLE
    for key in CANDIDATE_KEYS[:40]:
        source = ["RIVERA", "rivera"]
        assert not _own_rows(source, _sample(pool, source, M.UNIQUE, key))


def test_f6_two_values_over_neither_of_them_deliver() -> None:
    assert set(_sample(["M", "F"], ["x", "y"], M.REUSE, CANDIDATE_KEYS[0])) <= {"M", "F"}


# -- F8: the excluded slots of a large set ---------------------------------------------------------


def _pair_rule_slots(cell: object, labels: list[object]) -> list[int]:
    repeated = own_value.object_series([cell] * len(labels))
    same = own_value.own_value_rows(repeated, own_value.object_series(labels))
    return np.flatnonzero(same).tolist()


def _excluded(labels: list[object], cells: list[object]) -> list[list[int]]:
    values = SlotSet.of(labels)
    assert not values.small
    analysis = values.analyze(cells)
    return [analysis.excluded(i).slots().tolist() for i in range(len(cells))]


def test_f8_a_text_set_excludes_exactly_what_the_pair_rules_exclude() -> None:
    random = np.random.default_rng(1)
    parts = ["1", "0", ".", "e", "+", " ", "_", "a", "A", "nan", "inf", "é", "e\u0301", "ß", "ss"]
    parts += ["İ", "\u0131", "I", "i", "2020-01-01", "T", "True", "1.0", "\u0661", "\xa0", "\x00"]

    def word() -> str:
        return "".join(random.choice(parts) for _ in range(random.integers(1, 4)))

    labels: list[object] = [word() for _ in range(300)]
    cells: list[object] = [word() for _ in range(150)] + [str(v).upper() for v in labels[:150]]
    assert _excluded(labels, cells) == [_pair_rule_slots(c, labels) for c in cells]


def test_f8_a_set_of_dates_is_compared_by_the_pair_rules() -> None:
    labels: list[object] = [dt.date(2020, 1, 1) + dt.timedelta(days=i) for i in range(80)]
    cells: list[object] = ["2020-01-03 00:00:00", "2020-01-05"]
    assert _excluded(labels, cells) == [[2], [4]]


_NUMBER_LIKE = [
    "0", "-0", "+0", "00", "0.0", "1", "01", "1.0", "1.00", "+1", "-1", " 1 ", "1 ", "1_0", "10",
    "1e1", "1E+1", "10e0", "1e400", "1e500", "inf", "Inf", "Infinity", "-inf", "1e-400", "0e9",
    "nan", "NaN", "-nan", " nan ", "1,000", "1000", "1 000", "0x1", "\u0661", "\uff11", ".5",
    "0.5", "5e-1", "2020-01-01", "2020-01-01 00:00:00", "2020-01-01T00:00:00", "True", "true",
    "TRUE", "", " ", "a", "A", "\u00e9", "e\u0301", "\u00df", "ss", "\u0130", "i", "I",
    "\u0131", "12345678901234567890", "12345678901234567891",
]  # fmt: skip


def test_f8_texts_the_pair_rules_call_equal_have_equal_keys() -> None:
    """Why a large set of texts may be excluded through its key index."""
    pairs = [(a, b) for a in _NUMBER_LIKE for b in _NUMBER_LIKE]
    scan = identical_rows(
        own_value.object_series([a for a, _ in pairs]),
        own_value.object_series([b for _, b in pairs]),
    )
    for (a, b), same in zip(pairs, scan.tolist(), strict=True):
        if same or own_value.validator_identical(a, b):
            assert own_value.canonical_key(a) == own_value.canonical_key(b), (a, b)


# -- F7: one job, one answer on every route --------------------------------------------------------

LAST = ["Rivera", "Lee", "Hunter", "Okafor", "Silva", "Nguyen", "Marsh", "Ito"]
ROUTE_COLUMNS = [
    {
        "name": "last",
        "strategy": "faker",
        "provider": "person_last_name",
        "deterministic": True,
        "namespace": "last",
        "pool_size": 20,
    },
    {
        "name": "tone",
        "strategy": "faker",
        "provider": "random_choice",
        "deterministic": True,
        "namespace": "tone",
        "provider_config": {"elements": ["Red", "Green", "Blue", "Gold"]},
    },
]


def _job(
    tmp_path: Path,
    tables: dict[str, pa.Table],
    columns: dict[str, list[dict[str, Any]]],
    relationships: list[dict[str, Any]] | None = None,
    **run: Any,
) -> dict[str, pa.Table]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 5, "post_validation": False},
        "sources": {},
        "targets": {},
        "tables": [{"name": n, "columns": c} for n, c in columns.items()],
    }
    if relationships:
        raw["relationships"] = relationships
    for name, table in tables.items():
        pq.write_table(table, tmp_path / f"{name}.parquet")
        for side, stem in (("sources", name), ("targets", f"{name}_out")):
            path = str(tmp_path / f"{stem}.parquet")
            raw[side][name] = {"type": "file", "format": "parquet", "path": path}
    result = run_pipeline(
        PipelineConfig.model_validate(raw).model_dump(),
        tables,
        engine_version="own-value-fold",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **run,
    )
    return {
        name: result.outputs[name]
        if result.outputs.get(name) is not None
        else pq.read_table(tmp_path / f"{name}_out.parquet")
        for name in tables
    }


def _route_table(tmp_path: Path) -> pa.Table:
    """Sources in other spellings of the values the columns themselves deliver."""
    seed = pa.table(
        {c["name"]: pa.array([f"s{i}" for i in range(400)], pa.string()) for c in ROUTE_COLUMNS}
    )
    drawn = _job(tmp_path / "seed", {TABLE: seed}, {TABLE: ROUTE_COLUMNS})[TABLE]
    data = {}
    for name in drawn.column_names:
        cells = _spellings(sorted(set(drawn.column(name).to_pylist())))
        data[name] = pa.array([None, *(cells[i % len(cells)] for i in range(600))], pa.string())
    return pa.table(data)


def test_f7_the_whole_frame_and_chunked_routes_agree(tmp_path: Path) -> None:
    table = _route_table(tmp_path)
    chunk: dict[str, Any] = {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 50}
    runs: dict[str, dict[str, Any]] = {
        "full": {"execution_mode": "full_frame"},
        "pandas_chunks": {**chunk, "tuning": RunTuning(chunked_dispatcher=False)},
        "dispatcher_chunks": chunk,
    }
    got = {
        name: _job(tmp_path / name, {TABLE: table}, {TABLE: ROUTE_COLUMNS}, **kw)[TABLE]
        for name, kw in runs.items()
    }
    for name, out in got.items():
        for column in table.column_names:
            found = _own_rows(table.column(column).to_pylist(), out.column(column).to_pylist())
            assert not found, (name, column)
            assert out.column(column).to_pylist() == got["full"].column(column).to_pylist()


@pytest.mark.parametrize("policy", ["warn", "remap"])
def test_f7_a_relationship_job_agrees_on_every_route(policy: str, tmp_path: Path) -> None:
    key = {
        "name": "k",
        "strategy": "faker",
        "provider": "person_last_name",
        "namespace": "family",
        "cardinality_mode": "unique",
        "pool_size": 40,
    }
    seed = pa.table({"k": [f"s{i}" for i in range(30)]})
    pool = _job(tmp_path / "seed", {"p": seed}, {"p": [key]})["p"].column("k").to_pylist()
    keys = [v.upper() for v in pool]
    orphans = [f"{v.lower()}  " for v in pool]
    parent = pa.table({"k": keys})
    child = pa.table({"k": [*keys, *keys, *(orphans if policy == "remap" else [])]})
    relationships = [
        {
            "parent": {"table": "p", "columns": ["k"]},
            "children": [{"table": "q", "columns": ["k"]}],
            "orphan_policy": policy,
            "namespace": "family",
        }
    ]
    got = {
        mode: _job(
            tmp_path / mode,
            {"p": parent, "q": child},
            {"p": [key], "q": [key]},
            relationships,
            execution_mode=mode,
        )
        for mode in ("full_frame", "sequential")
    }
    for mode, out in got.items():
        for name, table in (("p", parent), ("q", child)):
            found = _own_rows(table.column("k").to_pylist(), out[name].column("k").to_pylist())
            assert not found, (mode, name, found)
            assert out[name].equals(got["full_frame"][name]), (mode, name)


# -- F9, F10, F11: what does not change ------------------------------------------------------------


def test_f9_an_upper_casing_formula_passes_the_post_run_checks(tmp_path: Path) -> None:
    table = pa.table({"v": pa.array(["rivera", "lee", "hunter", "okafor"] * 10, pa.string())})
    columns = [
        {"name": "v", "strategy": "formula", "provider_config": {"formula": "value.upper()"}}
    ]
    pq.write_table(table, tmp_path / "t.parquet")
    raw = {
        "version": 2,
        "global_settings": {"seed": 5},
        "sources": {
            TABLE: {"type": "file", "format": "parquet", "path": str(tmp_path / "t.parquet")}
        },
        "targets": {
            TABLE: {"type": "file", "format": "parquet", "path": str(tmp_path / "o.parquet")}
        },
        "tables": [{"name": TABLE, "columns": columns}],
        "validators": [{"name": "leak_check"}],
    }
    result = run_pipeline(
        PipelineConfig.model_validate(raw).model_dump(),
        {TABLE: table},
        engine_version="own-value-fold",
        key_provider=THROWAWAY_KEY_PROVIDER,
        post_validation=True,
        post_validation_enforce=True,
        execution_mode="full_frame",
    )
    assert result.quality_metrics["failed_checks"] == []
    assert result.outputs[TABLE].column("v").to_pylist()[:2] == ["RIVERA", "LEE"]


CODES = ["A10", "B20", "C30", "D40", "E50"]
CODE_SOURCE = [*CODES, *(c.lower() for c in CODES)]
# Recorded before the comparison folded letter case: these strategies do not use it.
CODE_SET_OUTPUT = ["B20", "E50", "B20", "E50", "D40", "B20", "B20", "D40", "D40", "A10"]
CATEGORICAL_OUTPUT = ["D40", "A10", "B20", "D40", "E50", "A10", "D40", "A10", "C30", "E50"]


def _column_output(tmp_path: Path, column: dict[str, Any], source: list[str]) -> list[str]:
    table = pa.table({"v": pa.array(source, pa.string())})
    out = _job(tmp_path, {TABLE: table}, {TABLE: [{"name": "v", **column}]})
    return out[TABLE].column("v").to_pylist()


def test_f10_code_set_and_categorical_bytes_are_unchanged(tmp_path: Path) -> None:
    pq.write_table(pa.table({"code": CODES}), tmp_path / "codes.parquet")
    code_set = {
        "strategy": "code_set",
        "namespace": "codes",
        "provider_config": {
            "code_set": "mine",
            "corpus_source": f"customer:{tmp_path / 'codes.parquet'}",
            "mode": "mask",
        },
    }
    categorical = {
        "strategy": "categorical",
        "namespace": "tones",
        "provider_config": {"categories": CODES},
    }
    assert _column_output(tmp_path / "a", code_set, CODE_SOURCE) == CODE_SET_OUTPUT
    assert _column_output(tmp_path / "b", categorical, CODE_SOURCE) == CATEGORICAL_OUTPUT


def test_f11_there_is_one_text_fold() -> None:
    root = Path(own_value.__file__).parents[1]
    homes = [p for p in root.rglob("*.py") if "def fold_text" in p.read_text(encoding="utf-8")]
    assert homes == [Path(own_value.__file__).with_name("cell_text.py")]
    assert _locality.fold_text is own_value.fold_text
