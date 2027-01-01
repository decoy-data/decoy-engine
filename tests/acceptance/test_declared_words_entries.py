"""Every entry that reads a CSV source reads a declared column by the rule of `test_declared_words`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine import read_csv_source, resolve_csv_dialect
from decoy_engine.config import PipelineConfigError
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.errors import ConfigError
from decoy_engine.execution.pipeline import _lifecycle_inputs
from decoy_engine.profile import (
    CsvDialect,
    DeclarationRequest,
    build_lazy_source,
    prepare_declared_sources,
    profile_source,
)
from decoy_engine.profile._lazy_csv import read_as_declared
from decoy_engine.profiling import scan_set
from decoy_engine.subset import select_subset, subset_request_from_config
from tests.acceptance._f06_support import column, config, validate
from tests.acceptance.test_declared_words import TEXT, _config


def _pair(folder: Path, declared: dict[str, Any]) -> dict[str, Any]:
    """A parent and a child whose key column `code` holds the word `NA`."""
    (folder / "p.csv").write_text("code\nNA\nEU\n", "utf-8")
    (folder / "c.csv").write_text("code,n\nNA,1\nEU,2\nXX,3\n", "utf-8")
    raw = config([column("code", **declared)], source_path=str(folder / "p.csv"), table="p")
    child = config(
        [column("code", **declared), column("n")], source_path=str(folder / "c.csv"), table="c"
    )
    for part in ("sources", "targets"):
        raw[part].update(child[part])
    raw["tables"] += child["tables"]
    raw["relationships"] = [
        {
            "parent": {"table": "p", "columns": ["code"]},
            "children": [{"table": "c", "columns": ["code"]}],
            "orphan_policy": "preserve",
            "namespace": "code",
        }
    ]
    return raw


def _scan(cfg: dict[str, Any], **options: Any) -> scan_set.ScanSet:
    declared = prepare_declared_sources(DeclarationRequest.for_scan(cfg, None)).scan_declaration
    return scan_set.scan_sources(
        declared.descriptors,
        relationships=declared.relationships,
        relationship_positions=declared.relationship_positions,
        **options,
    )


@pytest.mark.parametrize("strategy", ["head", "full", "random"])
def test_a_scan_of_a_pipeline_reads_its_declared_columns(strategy: Any, tmp_path: Path) -> None:
    cfg = _config(tmp_path, ["x", "NA", "", "y"], TEXT)
    [table] = _scan(cfg, strategy=strategy).tables
    assert table.null_counts == {"id": 0, "v": 1, "u": 2}
    # A saved scan and a starter config hold the descriptor a user can write.
    assert (
        table.descriptor == scan_set.validate_scan_inputs(cfg["sources"], None, ()).descriptors["t"]
    )


def test_a_scan_counts_the_keys_that_the_run_sees(tmp_path: Path) -> None:
    [found] = _scan(validate(_pair(tmp_path, TEXT))).relationships
    assert (found.parent_rows, found.parent_null_key_rows) == (2, 0)
    [child] = found.children
    assert (child.null_key_rows, child.orphan_rows) == (0, 1)  # XX


def test_a_user_cannot_write_the_declared_columns_into_a_source(tmp_path: Path) -> None:
    cfg = _config(tmp_path, ["x"], {})
    source = {**cfg["sources"]["t"], "lexeme_columns": ["v"]}
    with pytest.raises(PipelineConfigError):
        prepare_declared_sources(DeclarationRequest.for_scan({"sources": {"t": source}}, None))


# `§` is two bytes, so pandas takes its Python parser.
@pytest.mark.parametrize("sep", [",", "§"], ids=["comma", "two bytes"])
@pytest.mark.parametrize("header", [True, False], ids=["header", "headerless"])
@pytest.mark.parametrize("dtype", [None, str], ids=["inferred", "text"])
@pytest.mark.parametrize("columns", [["u"], ["v"], ["w", "v"], 1, 2])
def test_a_projection_leaves_the_other_columns_alone(
    columns: Any, dtype: Any, header: bool, sep: str, tmp_path: Path
) -> None:
    names = ["v", "u", "w"]
    path = tmp_path / "t.csv"
    lines = [sep.join(names)] if header else []
    path.write_text("\n".join([*lines, sep.join(["EU", "NA", "NA"])]) + "\n", "utf-8")
    dialect = CsvDialect(header, None if header else tuple(names), sep, ("v", "w"))
    frame = read_csv_source(path, dialect, table="t", dtype=dtype, columns=columns)
    kept = names[:columns] if isinstance(columns, int) else columns
    want = {"v": "EU", "u": None, "w": "NA"}
    got = {name: None if pd.isna(cell) else cell for name, cell in frame.iloc[0].items()}
    assert got == {name: want[name] for name in kept}


@pytest.mark.parametrize("sep", [",", "§"], ids=["comma", "two bytes"])
def test_the_empty_end_of_a_row_is_empty(sep: str, tmp_path: Path) -> None:
    cfg = _config(tmp_path, ["x"], TEXT, sep)
    Path(cfg["sources"]["t"]["path"]).write_text(
        f"id{sep}v{sep}u\n1{sep}NA{sep}a\n2{sep}{sep}\n", "utf-8"
    )
    counted = {c.name: c.null_count for c in profile_source(cfg, seed=7).tables[0].columns}
    assert counted == {"id": 0, "v": 1, "u": 1}
    descriptor = profile_descriptors(cfg)["t"]
    dialect = resolve_csv_dialect(descriptor)
    text = read_csv_source(descriptor["path"], dialect, table="t", dtype=str)
    assert [None if pd.isna(c) else c for c in text["v"]] == ["NA", None]


def test_a_subset_picks_by_the_word(tmp_path: Path) -> None:
    raw = _pair(tmp_path, TEXT)
    raw["subset"] = {
        "seeds": [
            {
                "table": "p",
                "mode": "filter",
                "key_columns": ["code"],
                "predicates": [{"column": "code", "op": "eq", "value": "NA"}],
            }
        ]
    }
    cfg = validate(raw)
    request = subset_request_from_config(cfg)
    assert request is not None
    lazy = {name: build_lazy_source(name, d) for name, d in cfg["sources"].items()}
    picked = select_subset(request, lazy, config=cfg)  # type: ignore[arg-type]
    assert {name: len(rows) for name, rows in picked.survivors.items()} == {"p": 1, "c": 1}


def test_the_memory_estimate_measures_the_word(tmp_path: Path) -> None:
    cfg = _config(tmp_path, ["NA", "NA"], TEXT)
    outcome = _lifecycle_inputs.read_samples(cfg, profile_source(cfg, seed=7).tables)
    assert outcome.tables is not None
    sizes = {c.spec.name: c.spec.unpriceable for c in outcome.tables[0].columns}
    assert sizes == {"id": False, "v": False, "u": True}


def test_a_source_used_again_follows_the_config_of_its_run(tmp_path: Path) -> None:
    declared = _config(tmp_path, ["x", "NA"], TEXT)
    plain = _config(tmp_path, ["x", "NA"], {})
    first = read_as_declared({"t": build_lazy_source("t", declared["sources"]["t"])}, declared)  # type: ignore[dict-item]
    assert first["t"].column_null_counts()["v"] == 0
    assert read_as_declared(first, plain)["t"].column_null_counts()["v"] == 1


@pytest.mark.parametrize("columns", ["region", b"region", 5, ["region", 5], {"region"}])
def test_a_dialect_takes_a_list_of_declared_names_only(columns: Any) -> None:
    """A bare name would be split into letters, and a one-letter column take the rule."""
    with pytest.raises(ConfigError, match="lexeme_columns") as caught:
        CsvDialect(lexeme_columns=columns)
    assert "region" not in str(caught.value)


@pytest.mark.filterwarnings("error:Both a converter")
@pytest.mark.parametrize("sep", [",", "§"], ids=["comma", "two bytes"])
def test_exact_text_keeps_an_empty_field_of_an_undeclared_column(sep: str, tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text(f"id{sep}v{sep}u\n1{sep}{sep}\n2{sep}NA{sep}NA\n3{sep}é1{sep}x\n", "utf-8")
    dialect = CsvDialect(delimiter=sep, lexeme_columns=("v",))
    frame = read_csv_source(path, dialect, table="t", exact_text=True)
    cells = [None if pd.isna(c) else c for c in frame["v"]]
    assert (cells, frame["u"].tolist()) == ([None, "NA", "é1"], ["", "NA", "x"])
