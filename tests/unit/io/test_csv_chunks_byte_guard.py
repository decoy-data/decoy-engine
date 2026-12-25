"""QA-CONNECT-2: the Arrow CSV path refuses a NUL byte and a lone CR like the local reader.

The guard sits on the byte stream before the framer, so the header, the field-name split and
every batch are covered. The framer itself still ends a record at a lone CR (its own grammar,
`test_csv_framer.py`); only the public reader refuses.
"""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine.io import BoundedReadError, ChunkBudget, iter_csv_chunks
from decoy_engine.validation_result import CODES

NUL = CODES.SOURCE_FILE_NUL_BYTE
CR = CODES.SOURCE_FILE_LONE_CR


def _budget(**kw: int) -> ChunkBudget:
    base = dict(chunk_budget_bytes=4096, max_chunk_rows=1000, max_row_bytes=1024)
    base.update(kw)
    return ChunkBudget(**base)


def _chunks(tmp_path: Path, raw: bytes, **kw: int) -> list[pa.Table]:
    path = tmp_path / "x.csv"
    path.write_bytes(raw)
    return list(iter_csv_chunks(str(path), _budget(**kw), table="t"))


BAD = {
    "nul_in_header": (b"i\x00d,v\n1,a\n", NUL),
    "nul_in_a_cell": (b"id,v\n1,a\n2,b\x00c\n", NUL),
    "lone_cr_in_header": (b"id,v\r1,a\n", CR),
    "lone_cr_in_a_record": (b"id,v\n1,a\n2,b\r3,c\n", CR),
    "lone_cr_in_quotes": (b'id,v\n1,"a\rb"\n', CR),
    "cr_at_eof": (b"id,v\r\n1,a\r\n2,b\r", CR),
}


@pytest.mark.parametrize("kind", sorted(BAD))
def test_a_bad_byte_is_refused_with_the_local_code(tmp_path: Path, kind: str) -> None:
    raw, code = BAD[kind]
    with pytest.raises(BoundedReadError) as info:
        _chunks(tmp_path, raw)
    err = info.value
    assert err.code == code
    assert str(err).startswith(f"{code} (table='t'")
    assert "2,b" not in str(err) and str(tmp_path) not in str(err)
    assert err.__cause__ is None and err.__context__ is None


def test_a_bad_byte_after_the_first_batches_is_refused(tmp_path: Path) -> None:
    """One row per batch: the bad row is far past the first chunk and still refuses."""
    raw = b"id,v\n" + b"1,a\n" * 50 + b"2,b\x00c\n"
    with pytest.raises(BoundedReadError) as info:
        _chunks(tmp_path, raw, max_chunk_rows=1)
    assert info.value.code == NUL


@pytest.mark.parametrize("ending", [b"\n", b"\r\n"], ids=["lf", "crlf"])
def test_lf_and_crlf_files_read_the_same_rows(tmp_path: Path, ending: bytes) -> None:
    raw = ending.join([b"id,v", b"1,a", b"2,b", b"3,c", b""])
    out = pa.concat_tables(_chunks(tmp_path, raw))
    assert out.column("id").to_pylist() == ["1", "2", "3"]
    assert out.column("v").to_pylist() == ["a", "b", "c"]
