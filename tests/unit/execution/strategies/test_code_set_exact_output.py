"""EXACT-PRODUCED-INTS E6: a code_set column keeps the original integer of a row whose lookup
failed, beside a null, and an empty chunk keeps the string type.

The source frames are built here as exact nullable integers, so these tests do not depend on how
a source file is read. A failed row keeps its original cell in the frame until quarantine; the
public row error carries the row index and a fixed reason, never the cell.
"""

from __future__ import annotations

import logging
import pathlib
from typing import Any

import pandas as pd
import pytest

from decoy_engine.execution._strategies._code_set import CodeSetHandler
from tests._code_set_memo import customer_corpus, make_ctx, make_seed

BIG = 2**53 + 1
BIGGER = 2**63 + 5


def _cfg(tmp_path: pathlib.Path, mode: str = "mask") -> dict[str, Any]:
    return {
        "code_set": "ab",
        "mode": mode,
        "chapter_preserve": True,
        "corpus_source": customer_corpus(tmp_path, ["A01", "A02"], ["A", "A"]),
    }


def _run(df: pd.DataFrame, cfg: dict[str, Any]) -> tuple[pd.DataFrame, Any]:
    ctx = make_ctx()
    out, _ = CodeSetHandler().run(df, "c", make_seed(cfg), ctx)
    return out, ctx


@pytest.mark.parametrize(
    ("dtype", "cells", "arrow"),
    [
        ("Int64", [BIG, None, BIG + 2, -(2**62) - 3], "int64"),
        ("UInt64", [BIGGER, None, BIGGER + 2], "uint64"),
    ],
)
@pytest.mark.parametrize("mode", ["mask", "gen"])
def test_failed_rows_keep_their_exact_integers_beside_a_null(
    tmp_path: pathlib.Path,
    caplog: pytest.LogCaptureFixture,
    dtype: str,
    cells: list[int | None],
    arrow: str,
    mode: str,
) -> None:
    df = pd.DataFrame({"c": pd.Series(cells, dtype=dtype)})
    with caplog.at_level(logging.DEBUG):
        out, ctx = _run(df, _cfg(tmp_path, mode))
    col = out["c"]
    assert [v for v in col if not pd.isna(v)] == [v for v in cells if v is not None]
    assert col.isna().tolist() == [v is None for v in cells]
    assert str(col.dtype).lower() == dtype.lower()
    assert [e.row_index for e in ctx.row_errors] == [
        i for i, v in enumerate(cells) if v is not None
    ]
    assert all(e.reason.endswith("(code_set_chapter_absent)") for e in ctx.row_errors)
    public = repr(ctx.row_errors) + "".join(r.getMessage() for r in caplog.records)
    assert not any(str(v) in public for v in cells if v is not None)


def test_valid_rows_keep_their_result_and_a_failed_row_its_integer(tmp_path: pathlib.Path) -> None:
    cells: list[Any] = ["A01", BIG, None, "A02", BIG]
    df = pd.DataFrame({"c": pd.Series(cells, dtype=object)})
    out, ctx = _run(df, _cfg(tmp_path))
    col = out["c"].tolist()
    assert col[1] == BIG and col[4] == BIG
    assert type(col[1]) is int
    assert pd.isna(col[2])
    assert isinstance(col[0], str) and col[0].startswith("A")
    assert isinstance(col[3], str) and col[3].startswith("A")
    assert [e.row_index for e in ctx.row_errors] == [1, 4]


def test_a_null_stays_null_and_a_string_column_keeps_text(tmp_path: pathlib.Path) -> None:
    df = pd.DataFrame({"c": pd.Series(["A01", None, "A02"], dtype=object)})
    out, ctx = _run(df, _cfg(tmp_path))
    col = out["c"]
    assert col.isna().tolist() == [False, True, False]
    assert col[1] is None
    assert all(isinstance(col[i], str) for i in (0, 2))
    assert ctx.row_errors == []


@pytest.mark.parametrize("source", [object, "Int64", "string"])
def test_an_empty_chunk_stays_string(tmp_path: pathlib.Path, source: Any) -> None:
    df = pd.DataFrame({"c": pd.Series([], dtype=source)})
    out, ctx = _run(df, _cfg(tmp_path))
    assert str(out["c"].dtype) == "string"
    assert len(out) == 0
    assert ctx.row_errors == []
