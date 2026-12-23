"""AT-T1, T2, T3, T5, T6 and the size bound of T8 for the shipped `us_zip5_city_state` 2.0 table.

Fail-before: the shipped table had 50 rows in 8 states, a `population` column and no digest
pin, and the build script did not exist.
"""

from __future__ import annotations

import hashlib
import importlib.util
import itertools
import sys
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.generation.composite import city_key
from decoy_engine.generation.pool import GenerationError
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.reference_tables import load_table
from decoy_engine.reference_tables._registry import DATA_DIR, SHIPPED_TABLES, shipped_path
from decoy_engine.transforms import geo_generalize
from decoy_engine.transforms.joint_mask import (
    JointMaskConfig,
    apply_joint_mask,
    validate_joint_mask_config,
)

ROOT = Path(__file__).resolve().parents[3]
SNAPSHOT = ROOT / "scripts/reference_tables/sources/geonames-US-2026-12-21.zip"
_META_KEYS = {
    "decoy_table_version",
    "decoy_table_license",
    "decoy_table_source",
    "decoy_table_attribution",
    "decoy_table_source_sha256",
    "decoy_table_snapshot",
}

_spec = importlib.util.spec_from_file_location(
    "build_us_zip5", ROOT / "scripts/reference_tables/build_us_zip5.py"
)
assert _spec and _spec.loader
BUILD = importlib.util.module_from_spec(_spec)
sys.modules["build_us_zip5"] = BUILD
_spec.loader.exec_module(BUILD)


def _rows() -> list[dict[str, str]]:
    table = load_table("us_zip5_city_state")
    return [table.row(i) for i in range(table.row_count)]


def test_every_shipped_file_has_a_registry_row_with_its_digest() -> None:
    files = {p.stem for p in DATA_DIR.glob("*.parquet")}
    assert files == set(SHIPPED_TABLES)
    for name, entry in SHIPPED_TABLES.items():
        assert hashlib.sha256(shipped_path(name).read_bytes()).hexdigest() == entry.sha256


def test_the_build_on_the_committed_snapshot_equals_the_shipped_table() -> None:
    built = BUILD.build_table(SNAPSHOT)
    shipped = pq.read_table(shipped_path("us_zip5_city_state"))
    assert built.schema.equals(shipped.schema)
    assert built.equals(shipped)
    meta = {k.decode(): v.decode() for k, v in (shipped.schema.metadata or {}).items()}
    assert set(meta) >= _META_KEYS
    assert meta["decoy_table_version"] == SHIPPED_TABLES["us_zip5_city_state"].version == "2.0"
    assert built.schema.metadata == shipped.schema.metadata


def test_a_snapshot_with_another_digest_is_refused(tmp_path: Path) -> None:
    other = tmp_path / "US.zip"
    other.write_bytes(SNAPSHOT.read_bytes() + b"x")
    with pytest.raises(BUILD.SnapshotError):
        BUILD.build_table(other)


def test_the_shipped_table_shape() -> None:
    rows = _rows()
    by_state: dict[str, list[dict[str, str]]] = {}
    for r in rows:
        by_state.setdefault(r["state"], []).append(r)
    assert len(by_state) == 51
    for state, group in by_state.items():
        assert len(group) >= 20, state
        assert len({city_key(r["city"]) for r in group}) >= 3, state
        assert len({r["state_name"] for r in group}) == 1, state
    assert all(len(r["zip"]) == 5 and r["zip"].isdigit() for r in rows)
    assert all(r[c].strip() for r in rows for c in ("zip", "city", "state", "state_name"))
    triples = [(r["city"], r["state"], r["zip"]) for r in rows]
    assert len(set(triples)) == len(triples)
    zip_states: dict[str, set[str]] = {}
    for r in rows:
        zip_states.setdefault(r["zip"], set()).add(r["state"])
    assert all(len(v) == 1 for v in zip_states.values())
    codes_by_name: dict[str, set[str]] = {}
    for r in rows:
        codes_by_name.setdefault(r["state_name"], set()).add(r["state"])
    assert all(len(v) == 1 for v in codes_by_name.values())


def test_each_state_and_each_city_of_a_state_is_one_contiguous_run() -> None:
    rows = _rows()
    assert [r["state"] for r in rows] == sorted(r["state"] for r in rows)
    state_runs = [k for k, _ in itertools.groupby(r["state"] for r in rows)]
    assert len(state_runs) == len(set(state_runs))
    city_runs = [k for k, _ in itertools.groupby((r["state"], city_key(r["city"])) for r in rows)]
    assert len(city_runs) == len(set(city_runs))
    assert [r["id"] for r in rows] == list(range(len(rows)))


def test_the_parquet_is_under_a_megabyte() -> None:
    assert shipped_path("us_zip5_city_state").stat().st_size < 1_000_000


def test_joint_mask_outputs_real_rows_and_the_population_column_is_gone() -> None:
    table = load_table("us_zip5_city_state")
    assert "population" not in table.column_names
    valid = {(r["zip"], r["city"], r["state"]) for r in _rows()}
    df = pd.DataFrame({"pid": [f"P{i}" for i in range(20)], "zip": "0", "city": "x", "state": "X"})
    cfg = JointMaskConfig.from_dict(
        {"columns": ["zip", "city", "state"], "reference": "us_zip5_city_state", "key_by": "pid"}
    )
    out = apply_joint_mask(df, cfg, mode="mask", job_seed=b"\xca\xfe" * 16, table="t")
    assert {(r.zip, r.city, r.state) for r in out.itertuples()} <= valid
    with pytest.raises(PlanCompileError) as err:
        validate_joint_mask_config(
            {"columns": ["population"], "reference": "us_zip5_city_state", "key_by": "pid"}
        )
    assert err.value.code == str(reasons.plan.JOINT_MASK_COLUMN_NOT_IN_REFERENCE)


def test_geo_generalize_state_level_finds_a_zip_the_old_table_lacked() -> None:
    cfg = geo_generalize.GeoGeneralizeConfig(
        type="zip", cascade=("state", "suppress"), k_threshold=1
    )
    out, _ = geo_generalize.cascade_zip_column(pd.DataFrame({"zip": ["02903"]}), "zip", cfg)
    assert out["zip"].tolist() == ["RI"]


def test_a_key_selects_the_row_at_its_hmac_position_in_id_order() -> None:
    from decoy_engine.internal.crypto import hmac_hex
    from decoy_engine.reference_tables._types import _KEYED_ACCESS_SALT

    table = load_table("us_zip5_city_state")
    digest = hmac_hex(_KEYED_ACCESS_SALT, "key-1")
    assert digest is not None
    assert table.keyed_row("key-1") == table.row(int(digest[:8], 16) % table.row_count)


def test_a_shipped_table_loads_once_per_process() -> None:
    assert load_table("us_zip5_city_state") is load_table("us_zip5_city_state")


def test_distinct_rows_are_deduplicated_before_python() -> None:
    table = load_table("us_zip5_city_state")
    pairs = table.distinct_rows("state", "state_name")
    assert len(pairs) == len(set(pairs)) == 51
    assert ("TX", "Texas") in pairs


def test_a_repeated_column_equals_the_plain_column() -> None:
    table = load_table("us_zip5_city_state")
    assert table.repeated_column("state") == table.column("state")


def test_a_repeated_column_keeps_a_null_cell() -> None:
    import pyarrow as pa

    from decoy_engine.reference_tables import ReferenceTable

    table = ReferenceTable(pa.table({"state": ["TX", None, "TX"]}), "nullable")
    assert table.repeated_column("state") == table.column("state") == ["TX", None, "TX"]


def test_a_dictionary_column_with_nulls_reads_as_its_values() -> None:
    import pyarrow as pa

    from decoy_engine.reference_tables import ReferenceTable

    first = pa.DictionaryArray.from_arrays(pa.array([0, 1]), pa.array(["TX", None]))
    second = pa.DictionaryArray.from_arrays(pa.array([0, None, 1]), pa.array(["CA", None]))
    table = ReferenceTable(pa.table({"state": pa.chunked_array([first, second])}), "dictionary")
    assert table.repeated_column("state") == ["TX", None, "CA", None, None]
    assert sorted(table.distinct_rows("state"), key=str) == [("CA",), ("TX",), (None,)]


def test_at_l10_a_row_with_no_candidate_left_is_refused_before_the_parquet_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two rows of one city: each source row blocks both, so a kept draw has no row left.
    rows = [(0, "11111", "Alpha", "XX", "Xland"), (1, "22222", "Alpha", "XX", "Xland")]
    with pytest.raises(GenerationError) as caught:
        BUILD.check_candidates(rows)
    assert caught.value.code == reasons.runtime.OWN_VALUE_NO_ALTERNATIVE

    monkeypatch.setattr(BUILD, "build_rows", lambda raw: rows)
    out = tmp_path / "out.parquet"
    assert BUILD.main([str(SNAPSHOT), "--out", str(out)]) == 1
    assert not out.exists()


def test_at_l10_a_table_with_a_second_city_in_the_state_passes() -> None:
    BUILD.check_candidates(
        [(0, "11111", "Alpha", "XX", "Xland"), (1, "22222", "Beta", "XX", "Xland")]
    )
