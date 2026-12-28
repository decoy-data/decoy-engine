"""A folder of Parquet part files read as one table (`decoy_engine.profile.parts`)."""

from __future__ import annotations

import ast
import os
import random
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from decoy_engine.profile.parts import PartsLazySource, _listing, parts_source

from decoy_engine.errors import PipelineValidationError
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.fileaccess import FileAccessDenied, Root, RootedFileAccess
from decoy_engine.fileaccess._local import LocalDirHandle
from decoy_engine.fileaccess._types import FileRole
from decoy_engine.profile import parts as parts_package
from decoy_engine.profile._readers import LazySource

# -- helpers --------------------------------------------------------------------------------


def _table(start: int, rows: int) -> pa.Table:
    return pa.table(
        {
            "id": pa.array(range(start, start + rows), pa.int64()),
            "secret_col": pa.array([f"v{i}" for i in range(start, start + rows)], pa.string()),
        }
    )


def _write(folder: Path, name: str, table: pa.Table, **kwargs: Any) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, folder / name, **kwargs)
    return folder / name


def _folder(tmp_path: Path, sizes: tuple[int, ...] = (3, 0, 5, 1)) -> tuple[Path, pa.Table]:
    """A folder of parts and the one table that holds the same rows."""
    folder = tmp_path / "secret_folder"
    start = 0
    tables = []
    for index, rows in enumerate(sizes):
        tables.append(_table(start, rows))
        _write(folder, f"part-{index:03d}.parquet", tables[-1])
        start += rows
    return folder, pa.concat_tables(tables)


def _source(folder: Path, pattern: str = "*.parquet", **kwargs: Any) -> PartsLazySource:
    return parts_source(folder, pattern, table="patients", **kwargs)


def _refused(source: PartsLazySource, code: str) -> str:
    with pytest.raises(PipelineValidationError) as raised:
        source.footer_facts()
    assert raised.value.code == f"source_file.{code}"
    assert raised.value.__cause__ is None
    message = str(raised.value)
    assert "patients" in message
    for hidden in ("secret_folder", "part-", ".parquet", os.sep):
        assert hidden not in message
    return message


def _changed(call: Any) -> str:
    with pytest.raises(ExecutionError) as raised:
        call()
    assert raised.value.code == "lazy_source_changed"
    message = str(raised.value)
    for hidden in ("secret_folder", "part-", ".parquet", os.sep):
        assert hidden not in message
    return message


# -- the read equals one file ---------------------------------------------------------------


@pytest.mark.parametrize("batch_rows", [1, 2, 4, 9, 100])
def test_reads_equal_one_file(tmp_path: Path, batch_rows: int) -> None:
    folder, whole = _folder(tmp_path)
    single = LazySource(_write(tmp_path, "one.parquet", whole))
    source = _source(folder)
    assert isinstance(source, LazySource)

    batches = list(source.iter_batches(batch_rows))
    wanted = list(single.iter_batches(batch_rows))
    assert [b.num_rows for b in batches] == [b.num_rows for b in wanted]
    assert all(b.equals(w, check_metadata=True) for b, w in zip(batches, wanted, strict=True))

    opened = source.open_batches(batch_rows, columns=["secret_col"])
    try:
        projected = list(opened.batches)
    finally:
        opened.close()
    wanted = list(single.iter_batches(batch_rows, columns=["secret_col"]))
    assert all(b.equals(w, check_metadata=True) for b, w in zip(projected, wanted, strict=True))
    assert opened.schema.equals(single.schema, check_metadata=True)

    assert source.to_table().equals(single.to_table(), check_metadata=True)
    assert source.to_table(["secret_col"]).equals(single.to_table(["secret_col"]))
    assert source.schema.equals(single.schema, check_metadata=True)
    assert source.num_rows == whole.num_rows


@pytest.mark.parametrize("sizes", [(0,), (0, 0)])
def test_zero_rows_in_every_part(tmp_path: Path, sizes: tuple[int, ...]) -> None:
    folder, whole = _folder(tmp_path, sizes)
    source = _source(folder)
    assert list(source.iter_batches(10)) == []
    assert source.to_table().equals(whole)


def test_dictionary_columns_read_as_one_file(tmp_path: Path) -> None:
    frames = [pd.DataFrame({"c": pd.Categorical(v)}) for v in (["a", "b"], ["c", "a", "a"])]
    folder = tmp_path / "secret_folder"
    for index, frame in enumerate(frames):
        _write(folder, f"part-{index}.parquet", pa.Table.from_pandas(frame))
    source = _source(folder)
    batches = list(source.iter_batches(4))
    assert [b.num_rows for b in batches] == [4, 1]
    assert [v for b in batches for v in b.column(0).to_pylist()] == ["a", "b", "c", "a", "a"]
    assert source.to_table().column("c").to_pylist() == ["a", "b", "c", "a", "a"]


def test_unknown_or_empty_columns(tmp_path: Path) -> None:
    source = _source(_folder(tmp_path)[0])
    for call in (
        lambda: source.to_table(["nope"]),
        lambda: source.iter_batches(2, columns=["nope"]),
    ):
        with pytest.raises(ValueError, match="unknown column"):
            call()
    assert [b.num_rows for b in source.iter_batches(4, columns=[])] == [4, 4, 1]


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, None])
def test_batch_size_is_checked_at_the_call(tmp_path: Path, bad: object) -> None:
    source = _source(_folder(tmp_path)[0])
    with pytest.raises(ValueError, match="batch_rows"):
        source.iter_batches(bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="batch_rows"):
        source.open_batches(bad)  # type: ignore[arg-type]


# -- 1. order -------------------------------------------------------------------------------


class _ShuffledDir:
    """A directory handle whose listing comes back in a shuffled order."""

    def __init__(self, inner: Any, seed: int) -> None:
        self._inner, self._seed = inner, seed

    def entries(self) -> Iterator[Any]:
        entries = list(self._inner.entries())
        random.Random(self._seed).shuffle(entries)
        return iter(entries)

    def open_file(self, rel: str) -> Any:
        return self._inner.open_file(rel)


def test_order_is_by_name_bytes_whatever_the_listing_order(tmp_path: Path) -> None:
    folder = tmp_path / "secret_folder"
    names = ["part-10.parquet", "part-2.parquet", "Z.parquet", "a.parquet", "é.parquet"]
    for name in names:
        _write(folder, name, _table(0, 1))
    local = LocalDirHandle(str(folder))
    orders = []
    for seed in (1, 2, 3):
        listing = _listing.list_folder(_ShuffledDir(local, seed), "*.parquet", "patients")
        orders.append([p.name for p in listing.parts])
    assert orders == [sorted(names, key=str.encode)] * 3


# -- 2. what is a part ----------------------------------------------------------------------


def _file(name: str) -> Any:
    return lambda folder: _write(folder, name, _table(100, 1))


def _dir(name: str) -> Any:
    return lambda folder: (folder / name).mkdir()


def _link(name: str, target: str) -> Any:
    return lambda folder: (folder / name).symlink_to(folder / target)


def _fifo(name: str) -> Any:
    return lambda folder: os.mkfifo(folder / name)


@pytest.mark.parametrize(
    ("make", "code"),
    [
        (_dir("_delta_log"), "parts_not_plain"),
        (_dir(".hoodie"), "parts_not_plain"),
        (_dir("_temporary"), "parts_not_plain"),
        (_file("_temporary"), "parts_not_plain"),
        (_dir("dt=2026-01-01"), "parts_has_subfolder"),
        (_dir("sub"), "parts_has_subfolder"),
        (_dir("dir.parquet"), "parts_has_subfolder"),
        (_link("link.parquet", "part-000.parquet"), "parts_not_regular"),
        (_link("gone.parquet", "nowhere"), "parts_not_regular"),
        (_fifo("pipe.parquet"), "parts_not_regular"),
        (lambda folder: (folder / "empty.parquet").touch(), "parts_unreadable"),
        (lambda folder: (folder / "text.parquet").write_text("not parquet"), "parts_unreadable"),
    ],
)
def test_child_that_refuses(tmp_path: Path, make: Any, code: str) -> None:
    folder, _ = _folder(tmp_path)
    make(folder)
    _refused(_source(folder), code)


@pytest.mark.parametrize(
    ("make", "unmatched"),
    [
        (_file("_SUCCESS"), 0),
        (_file("_metadata"), 0),
        (_file(".part-000.parquet.crc"), 0),
        (_file(".hidden.parquet"), 0),
        (_dir(".spark-staging"), 0),
        (_dir("_tmp"), 0),
        (_file("notes.txt"), 1),
        (_file("PART.PARQUET"), 1),
        (_link("latest", "part-000.parquet"), 1),
    ],
)
def test_child_that_is_not_a_part(tmp_path: Path, make: Any, unmatched: int) -> None:
    folder, whole = _folder(tmp_path)
    make(folder)
    assert _source(folder).to_table().equals(whole)
    listing = _listing.list_folder(LocalDirHandle(str(folder)), "*.parquet", "patients")
    assert (len(listing.parts), listing.unmatched) == (4, unmatched)


@pytest.mark.parametrize(
    ("pattern", "names"),
    [
        ("*", ["a1.parquet", "a[1].parquet", "b.pq"]),
        ("a?.parquet", ["a1.parquet"]),
        ("a[1].parquet", ["a[1].parquet"]),
        ("*.pq", ["b.pq"]),
        ("a*", ["a1.parquet", "a[1].parquet"]),
    ],
)
def test_pattern_matches_the_whole_name(tmp_path: Path, pattern: str, names: list[str]) -> None:
    folder = tmp_path / "secret_folder"
    for name in ("a1.parquet", "a[1].parquet", "b.pq"):
        _write(folder, name, _table(0, 1))
    listing = _listing.list_folder(LocalDirHandle(str(folder)), pattern, "patients")
    assert [p.name for p in listing.parts] == names


def test_no_match_and_too_many(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder, _ = _folder(tmp_path)
    _refused(_source(folder, "*.none"), "parts_no_parts")
    monkeypatch.setattr(_listing, "MAX_PARTS", 3)
    _refused(_source(folder), "parts_too_many")
    monkeypatch.setattr(_listing, "MAX_PARTS", 4)
    assert _source(folder).num_rows == 9


def test_path_that_is_not_a_folder(tmp_path: Path) -> None:
    folder, _ = _folder(tmp_path)
    _refused(_source(folder / "part-000.parquet"), "parts_not_folder")
    _refused(_source(tmp_path / "secret_folder_missing"), "parts_not_folder")


def test_a_link_to_the_folder_is_followed(tmp_path: Path) -> None:
    folder, whole = _folder(tmp_path)
    (tmp_path / "current").symlink_to(folder)
    assert _source(tmp_path / "current").to_table().equals(whole)


@pytest.mark.parametrize("error", [PermissionError, FileNotFoundError, OSError])
def test_listing_failure_is_coded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[OSError]
) -> None:
    folder, _ = _folder(tmp_path)

    def fail(_path: object) -> Any:
        raise error(13, "denied", str(folder))

    monkeypatch.setattr(os, "scandir", fail)
    code = "parts_not_folder" if error is FileNotFoundError else "parts_unreadable"
    _refused(_source(folder), code)


def test_part_that_disappears_or_denies_after_the_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, _ = _folder(tmp_path)

    def fail(*_args: object, **_kwargs: object) -> Any:
        raise PermissionError(13, "denied", str(folder))

    monkeypatch.setattr(pq, "ParquetFile", fail)
    assert "part 1 of 4" in _refused(_source(folder), "parts_unreadable")


def test_resource_failures_keep_their_type(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder, _ = _folder(tmp_path)

    def fail(*_args: object, **_kwargs: object) -> Any:
        raise MemoryError

    monkeypatch.setattr(pq, "ParquetFile", fail)
    with pytest.raises(MemoryError):
        _source(folder).footer_facts()


def test_part_name_that_is_not_utf8(tmp_path: Path) -> None:
    folder, whole = _folder(tmp_path)
    data = (folder / "part-000.parquet").read_bytes()
    with open(os.path.join(os.fsencode(folder), b"\xff.txt"), "wb") as handle:
        handle.write(data)
    assert _source(folder).to_table().equals(whole)
    with open(os.path.join(os.fsencode(folder), b"\xff.parquet"), "wb") as handle:
        handle.write(data)
    assert "UTF-8" in _refused(_source(folder), "parts_unreadable")


# -- 3. the schema rule ---------------------------------------------------------------------


def _pandas(frame: pd.DataFrame) -> pa.Table:
    return pa.Table.from_pandas(frame)


_BASE = pa.table({"secret_col": pa.array([1, 2], pa.int64()), "b": pa.array(["x", "y"])})


def _with(column: pa.Array, name: str = "secret_col") -> pa.Table:
    return _BASE.set_column(0, name, column)


_DIFFERENT = {
    "name": _BASE.rename_columns(["other", "b"]),
    "case": _BASE.rename_columns(["Secret_col", "b"]),
    "count": _BASE.drop_columns(["b"]),
    "extra": _BASE.append_column("c", pa.array([1, 2])),
    "order": _BASE.select(["b", "secret_col"]),
    "narrower": _with(pa.array([1, 2], pa.int32())),
    "large": _BASE.set_column(1, "b", pa.array(["x", "y"], pa.large_string())),
    "required": _BASE.cast(
        pa.schema([pa.field("secret_col", pa.int64(), nullable=False), pa.field("b", pa.string())])
    ),
    "dictionary": _BASE.set_column(1, "b", pa.array(["x", "y"]).dictionary_encode()),
    "null_type": _with(pa.nulls(2)),
}


@pytest.mark.parametrize("kind", sorted(_DIFFERENT))
@pytest.mark.parametrize("swap", [False, True])
def test_schema_difference_refuses_before_any_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, swap: bool
) -> None:
    folder = tmp_path / "secret_folder"
    first, second = (_DIFFERENT[kind], _BASE) if swap else (_BASE, _DIFFERENT[kind])
    _write(folder, "part-0.parquet", first)
    _write(folder, "part-1.parquet", second)
    reads: list[str] = []
    for owner, name in [
        (pq.ParquetFile, "iter_batches"),
        (pq.ParquetFile, "read_row_group"),
        (pq.ParquetFile, "read_row_groups"),
        (pq.ParquetFile, "read"),
        (pq, "read_table"),
    ]:
        real = getattr(owner, name)

        def count(*args: Any, _real: Any = real, _name: str = name, **kwargs: Any) -> Any:
            reads.append(_name)
            return _real(*args, **kwargs)

        monkeypatch.setattr(owner, name, count)
    for read in (
        lambda s: s.footer_facts(),
        lambda s: list(s.iter_batches(1)),
        lambda s: s.open_batches(1),
        lambda s: s.to_table(),
    ):
        with pytest.raises(PipelineValidationError) as raised:
            read(_source(folder))
        assert raised.value.code == "source_file.parts_schema_mismatch"
    assert reads == []
    message = str(raised.value)
    assert "part 2 of 2" in message
    assert "secret_folder" not in message and "part-" not in message
    assert ("typed schema" in message) is (kind == "null_type")


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (pd.DataFrame({"a": pd.array([1], "Int64")}), pd.DataFrame({"a": [1]})),
        (
            pd.DataFrame({"a": [1]}, index=pd.Index([5], name="k")),
            pd.DataFrame({"a": [1], "k": [5]}),
        ),
        (pd.DataFrame({"a": [1]}), None),
    ],
)
def test_pandas_block_difference_refuses(
    tmp_path: Path, first: pd.DataFrame, second: pd.DataFrame | None
) -> None:
    folder = tmp_path / "secret_folder"
    one = _pandas(first)
    two = one.replace_schema_metadata(None) if second is None else _pandas(second)
    _write(folder, "part-0.parquet", one)
    _write(folder, "part-1.parquet", two)
    _refused(_source(folder), "parts_schema_mismatch")


def test_range_index_size_does_not_count(tmp_path: Path) -> None:
    folder = tmp_path / "secret_folder"
    whole = pd.DataFrame({"a": [1, 2, 3, 4, 5], "b": list("abcde")})
    _write(folder, "part-0.parquet", _pandas(whole.iloc[:2].reset_index(drop=True)))
    _write(folder, "part-1.parquet", _pandas(whole.iloc[2:].reset_index(drop=True)))
    single = LazySource(_write(tmp_path, "one.parquet", _pandas(whole)))
    source = _source(folder)
    assert source.schema.equals(single.schema, check_metadata=True)
    assert source.to_table().equals(single.to_table(), check_metadata=True)
    pd.testing.assert_frame_equal(source.to_table().to_pandas(), whole)


def test_accepted_differences(tmp_path: Path) -> None:
    folder = tmp_path / "secret_folder"
    first = _BASE.replace_schema_metadata({"who": "first"})
    later = pa.table(
        [pa.nulls(2, pa.int64()), pa.array(["z", None])],
        schema=pa.schema(
            [pa.field("secret_col", pa.int64(), metadata={"k": "v"}), pa.field("b", pa.string())],
            metadata={"who": "second"},
        ),
    )
    _write(folder, "part-0.parquet", first)
    _write(folder, "part-1.parquet", later)
    _write(folder, "part-2.parquet", _BASE.slice(0, 0))
    source = _source(folder)
    table = source.to_table()
    assert table.num_rows == 4
    assert table.schema.equals(first.schema, check_metadata=True)
    for batch in source.iter_batches(3):
        assert batch.schema.equals(first.schema, check_metadata=True)


def test_null_type_in_every_part_is_one_type(tmp_path: Path) -> None:
    folder = tmp_path / "secret_folder"
    for index in range(2):
        _write(folder, f"part-{index}.parquet", _with(pa.nulls(2)))
    assert _source(folder).to_table().num_rows == 4


# -- 4. many parts --------------------------------------------------------------------------

_LIMITED = textwrap.dedent(
    """
    import resource, sys
    from decoy_engine.profile.parts import parts_source
    source = parts_source(sys.argv[1], "*.parquet", table="t")
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    assert source.num_rows == 2000
    print([b.num_rows for b in source.iter_batches(500)])
    opened = source.open_batches(700)
    print([b.num_rows for b in opened.batches])
    print(source.to_table().num_rows)
    """
)


@pytest.mark.skipif(sys.platform == "win32", reason="needs RLIMIT_NOFILE")
def test_two_thousand_parts_under_a_small_file_limit(tmp_path: Path) -> None:
    folder = tmp_path / "secret_folder"
    one = _table(0, 1)
    for index in range(2000):
        _write(folder, f"part-{index:05d}.parquet", one)
    env = dict(os.environ, PYTHONPATH=str(Path(parts_package.__file__).parents[3]))
    done = subprocess.run(  # noqa: S603 - this interpreter and a fixed script
        [sys.executable, "-c", _LIMITED, str(folder)],
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == ["[500, 500, 500, 500]", "[700, 700, 600]", "2000"]


# -- 5. facts -------------------------------------------------------------------------------


def test_facts_are_those_of_the_parts_together(tmp_path: Path) -> None:
    folder = tmp_path / "secret_folder"
    first = pa.table({"a": pa.array([1, None, 3, 4]), "b": pa.array([None, None, "x", "y"])})
    second = pa.table({"a": pa.array([None, 2]), "b": pa.array(["q", None])})
    _write(folder, "part-0.parquet", first, row_group_size=3)
    _write(folder, "part-1.parquet", second)
    whole = LazySource(_write(tmp_path, "one.parquet", pa.concat_tables([first, second])))
    facts, single = _source(folder).footer_facts(), whole.footer_facts()
    assert (facts.num_rows, facts.null_counts) == (single.num_rows, single.null_counts)
    assert facts.schema.equals(single.schema, check_metadata=True)
    assert (facts.row_groups, facts.max_row_group_rows) == (3, 3)
    assert facts.max_row_group_bytes == max(
        pq.read_metadata(path).row_group(i).total_byte_size
        for path in sorted(folder.iterdir())
        for i in range(pq.read_metadata(path).num_row_groups)
    )
    assert _source(folder).column_null_counts() == {"a": 2, "b": 3}


@pytest.mark.parametrize("unknown", [0, 1])
def test_a_null_count_one_part_does_not_know_is_unknown(tmp_path: Path, unknown: int) -> None:
    folder = tmp_path / "secret_folder"
    for index in range(2):
        _write(folder, f"part-{index}.parquet", _BASE, write_statistics=index != unknown)
    assert _source(folder).column_null_counts() == {"secret_col": None, "b": None}


# -- 6. the pin -----------------------------------------------------------------------------


def _add(folder: Path) -> None:
    _write(folder, "part-0005.parquet", _table(50, 1))


def _append(folder: Path) -> None:
    _write(folder, "part-999.parquet", _table(50, 1))


def _remove(folder: Path) -> None:
    (folder / "part-002.parquet").unlink()


def _replace(folder: Path) -> None:
    _write(folder.parent, "swap.parquet", _table(3, 5)).rename(folder / "part-002.parquet")


def _rename(folder: Path) -> None:
    (folder / "part-002.parquet").rename(folder / "part-800.parquet")


def _link_over(folder: Path) -> None:
    (folder / "part-002.parquet").unlink()
    (folder / "part-002.parquet").symlink_to(folder / "part-000.parquet")


def _empty_folder(folder: Path) -> None:
    for path in folder.iterdir():
        path.unlink()


def _drop_folder(folder: Path) -> None:
    _empty_folder(folder)
    folder.rmdir()


def _add_subfolder(folder: Path) -> None:
    (folder / "sub").mkdir()


_CHANGES = {
    _add: "a part was added at position 2 of 5",
    _append: "a part was added at position 5 of 5",
    _remove: "part 3 of 4 was removed",
    _replace: "part 3 of 4 was replaced or edited",
    _rename: "part 3 of 4 was renamed",
    _link_over: "the folder no longer lists as it did",
    _empty_folder: "the folder no longer lists as it did",
    _drop_folder: "the folder no longer lists as it did",
    _add_subfolder: "the folder no longer lists as it did",
}


@pytest.mark.parametrize("change", list(_CHANGES), ids=lambda c: c.__name__)
@pytest.mark.parametrize("read", ["facts", "batches", "open", "table", "schema", "cached"])
def test_a_change_between_two_reads_refuses(tmp_path: Path, change: Any, read: str) -> None:
    folder, _ = _folder(tmp_path)
    source = _source(folder)
    source.footer_facts()
    change(folder)
    call = {
        "facts": source.footer_facts,
        "batches": lambda: list(source.iter_batches(2)),
        "open": lambda: source.open_batches(2),
        "table": source.to_table,
        "schema": lambda: source.schema,
        "cached": source.cached_facts,
    }[read]
    assert _CHANGES[change] in _changed(call)
    assert _CHANGES[change] in _changed(call)  # the pin is never taken again


@pytest.mark.parametrize("change", list(_CHANGES), ids=lambda c: c.__name__)
@pytest.mark.parametrize("opened", [False, True])
def test_a_change_during_a_stream_refuses(tmp_path: Path, change: Any, opened: bool) -> None:
    folder, _ = _folder(tmp_path)
    source = _source(folder)
    batches = source.open_batches(2).batches if opened else source.iter_batches(2)
    next(batches)
    change(folder)
    _changed(lambda: list(batches))


def test_a_change_after_the_last_batch_refuses_the_end(tmp_path: Path) -> None:
    folder, _ = _folder(tmp_path, (2, 2))
    batches = _source(folder).iter_batches(2)
    next(batches), next(batches)
    _add(folder)
    _changed(lambda: next(batches))


def test_a_change_during_to_table_or_the_footer_read_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, start in (("read_table", "table"), ("ParquetFile", "facts")):
        folder, _ = _folder(tmp_path / start)
        source = _source(folder)
        if start == "table":
            source.footer_facts()
        real = getattr(pq, name)

        def swap(*args: Any, _real: Any = real, _folder: Path = folder, **kwargs: Any) -> Any:
            out = _real(*args, **kwargs)
            _write(_folder, "part-999.parquet", _table(50, 1))
            return out

        with monkeypatch.context() as patch:
            patch.setattr(pq, name, swap)
            _changed(source.to_table if start == "table" else source.footer_facts)


def test_a_file_that_is_not_a_part_may_change(tmp_path: Path) -> None:
    folder, whole = _folder(tmp_path)
    source = _source(folder)
    source.footer_facts()
    (folder / "notes.txt").write_text("x")
    (folder / "_SUCCESS").touch()
    assert source.to_table().equals(whole)


# -- 7. the file-access policy --------------------------------------------------------------


@pytest.fixture
def rooted(tmp_path: Path) -> Iterator[RootedFileAccess]:
    (tmp_path / "root").mkdir()
    fd = os.open(tmp_path / "root", os.O_RDONLY | os.O_DIRECTORY)
    try:
        yield RootedFileAccess(
            [Root("r", fd, frozenset({FileRole.SOURCE}), frozenset({"read", "read_dir"}), "data")]
        )
    finally:
        os.close(fd)


@pytest.mark.skipif(sys.platform != "linux", reason="RootedFileAccess needs openat2")
def test_a_rooted_policy_reads_inside_its_root_and_nowhere_else(
    tmp_path: Path, rooted: RootedFileAccess
) -> None:
    inside, whole = _folder(tmp_path / "root")
    outside, _ = _folder(tmp_path / "elsewhere")
    assert _source(Path("data/secret_folder"), file_access=rooted).to_table().equals(whole)
    (tmp_path / "root" / "escape").symlink_to(outside)
    for path in (str(outside), "data/escape", "data/../../elsewhere/secret_folder"):
        with pytest.raises(FileAccessDenied):
            _source(Path(path), file_access=rooted).footer_facts()
    (inside / "part-900.parquet").symlink_to(outside / "part-000.parquet")
    _refused(_source(Path("data/secret_folder"), file_access=rooted), "parts_not_regular")


# -- structure ------------------------------------------------------------------------------


@pytest.mark.parametrize("module", ["_agree.py", "_source.py"])
def test_agreement_and_streaming_do_not_import_the_listing(module: str) -> None:
    tree = ast.parse((Path(parts_package.__file__).parent / module).read_text(encoding="utf-8"))
    names = [
        name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for name in [getattr(node, "module", None), *(a.name for a in node.names)]
        if name
    ]
    assert names
    assert not [n for n in names if "_listing" in n or n == "decoy_engine.profile.parts"]
