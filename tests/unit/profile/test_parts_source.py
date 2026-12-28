"""A folder of Parquet part files read as one table (`decoy_engine.profile.parts`)."""

from __future__ import annotations

import ast
import functools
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

from decoy_engine.errors import PipelineValidationError
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.fileaccess import FileAccessDenied, Root, RootedFileAccess
from decoy_engine.fileaccess._local import LocalDirHandle
from decoy_engine.fileaccess._types import FileRole
from decoy_engine.profile import parts as parts_package
from decoy_engine.profile._readers import LazySource
from decoy_engine.profile.parts import PartsLazySource, _listing, _source, parts_source


def _table(start: int, rows: int) -> pa.Table:
    values = range(start, start + rows)
    return pa.table(
        {
            "id": pa.array(values, pa.int64()),
            "secret_col": pa.array([f"v{i}" for i in values], pa.string()),
        }
    )


def _write(folder: Path, name: str, table: pa.Table, **kwargs: Any) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, folder / name, **kwargs)
    return folder / name


def _parts(tmp_path: Path, *tables: pa.Table) -> Path:
    for index, table in enumerate(tables):
        _write(tmp_path / "secret_folder", f"part-{index:03d}.parquet", table)
    return tmp_path / "secret_folder"


def _folder(tmp_path: Path, sizes: tuple[int, ...] = (3, 0, 5, 1)) -> tuple[Path, pa.Table]:
    """A folder of parts and the one table that holds the same rows."""
    tables = [_table(sum(sizes[:i]), rows) for i, rows in enumerate(sizes)]
    return _parts(tmp_path, *tables), pa.concat_tables(tables)


def _open(folder: Path, pattern: str = "*.parquet", **kwargs: Any) -> PartsLazySource:
    return parts_source(folder, pattern, table="patients", **kwargs)


def _list(folder: Path, pattern: str = "*.parquet") -> _listing.Listing:
    return _listing.list_folder(LocalDirHandle(str(folder)), pattern, "patients")


def _refused(call: Any, code: str) -> str:
    """The message of the coded refusal `call` raises, which names no path or part."""
    changed = code == "lazy_source_changed"
    with pytest.raises(ExecutionError if changed else PipelineValidationError) as raised:
        call()
    assert raised.value.code == (code if changed else f"source_file.{code}")
    assert raised.value.__cause__ is None
    message = str(raised.value)
    assert not [h for h in ("secret_folder", "part-", ".parquet", os.sep) if h in message]
    return message


# -- the read equals one file ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("sizes", "batch_rows"), [*(((3, 0, 5, 1), n) for n in (1, 2, 4, 9, 100)), ((0, 0), 3)]
)
def test_reads_equal_one_file(tmp_path: Path, sizes: tuple[int, ...], batch_rows: int) -> None:
    folder, whole = _folder(tmp_path, sizes)
    single = LazySource(_write(tmp_path, "one.parquet", whole))
    source = _open(folder)
    assert isinstance(source, LazySource)
    for columns in (None, ["secret_col"]):
        opened = source.open_batches(batch_rows, columns=columns)
        wanted = list(single.iter_batches(batch_rows, columns=columns))
        direct = source.iter_batches(batch_rows, columns=columns)
        for batches in (list(opened.batches), list(direct)):
            assert [b.num_rows for b in batches] == [b.num_rows for b in wanted]
            assert all(
                b.equals(w, check_metadata=True) for b, w in zip(batches, wanted, strict=True)
            )
        opened.close()
        assert opened.schema.equals(single.schema, check_metadata=True)
        assert source.to_table(columns).equals(single.to_table(columns), check_metadata=True)
    assert source.schema.equals(single.schema, check_metadata=True)
    assert source.num_rows == whole.num_rows


def test_columns_and_batch_size_at_the_call(tmp_path: Path) -> None:
    source = _open(_folder(tmp_path)[0])
    for read in (source.iter_batches, source.open_batches):
        for bad in (0, -1, True, 1.5, None):
            with pytest.raises(ValueError, match="batch_rows"):
                read(bad)  # type: ignore[arg-type]
    for call in (lambda: source.to_table(["no"]), lambda: source.iter_batches(2, columns=["no"])):
        with pytest.raises(ValueError, match="unknown column"):
            call()
    assert [b.num_rows for b in source.iter_batches(4, columns=[])] == [4, 4, 1]
    assert source.to_table([]).num_rows == 9


def _outcome(call: Any) -> Any:
    """What a read gives, or the text of the Arrow error it raises."""
    try:
        read = call()
        table = read if isinstance(read, pa.Table) else pa.Table.from_batches(list(read))
    except pa.ArrowException as exc:
        return str(exc)
    return (table.schema.to_string(), [column.to_pylist() for column in table.columns])


def _dictionary(values: list[str]) -> pa.Table:
    encoded = pa.array(values).dictionary_encode()
    listed = pa.ListArray.from_arrays(list(range(len(values) + 1)), encoded)
    return pa.table({"c": encoded, "listed": listed})


def _nested(values: list[str]) -> pa.Table:
    rows = [{"k": v, "j": 1} for v in values]
    return pa.table({"s": rows, "t": [[v] for v in values]})


def _duplicate(values: list[str]) -> pa.Table:
    return pa.table([pa.array(values), pa.array([len(v) for v in values])], names=["a", "a"])


@pytest.mark.parametrize(
    ("shape", "selections"),
    [
        (_dictionary, [None, ["c"]]),
        (_nested, [None, ["s"], ["s.k"], ["t", "s"]]),
        (_duplicate, [None, ["a"], ["a", "a"]]),
    ],
)
def test_column_shapes_read_as_one_file(tmp_path: Path, shape: Any, selections: list[Any]) -> None:
    """Each part has its own dictionaries, and a batch of three crosses the part edge."""
    tables = [shape(["a", "bb"]), shape(["ccc", "a", "a"])]
    with pq.ParquetWriter(tmp_path / "one.parquet", tables[0].schema) as writer:
        for table in tables:
            writer.write_table(table)
    source = _open(_parts(tmp_path, *tables))
    single = LazySource(tmp_path / "one.parquet")
    assert [b.num_rows for b in source.iter_batches(3)] == [3, 2]

    for columns in selections:
        table = _outcome(lambda c=columns: single.to_table(c))
        batches = _outcome(lambda c=columns: single.iter_batches(3, columns=c))
        assert _outcome(lambda c=columns: source.to_table(c)) == table, columns
        # Arrow cuts no batch across two dictionaries of a nested column of one file.
        wanted = table if isinstance(batches, str) else batches
        assert _outcome(lambda c=columns: source.iter_batches(3, columns=c)) == wanted, columns


def test_a_join_of_several_arrow_batches_loses_no_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past 2 GiB in one column Arrow combines into more than one chunk."""
    folder, whole = _folder(tmp_path)
    monkeypatch.setattr(_source, "_combined", pa.Table.from_batches)
    batches = list(_open(folder).iter_batches(4))
    assert len(batches) > 3
    assert pa.Table.from_batches(batches).equals(whole)
    monkeypatch.setattr(_source, "_join", lambda held: held[:1])
    _refused(lambda: list(_open(folder).iter_batches(4)), "parts_unreadable")


# -- order and what is a part ---------------------------------------------------------------


class _ShuffledDir(LocalDirHandle):
    seed = 0

    def entries(self) -> Iterator[Any]:
        entries = list(super().entries())
        random.Random(self.seed).shuffle(entries)
        return iter(entries)


def test_order_is_by_name_bytes_whatever_the_listing_order(tmp_path: Path) -> None:
    folder = tmp_path / "secret_folder"
    names = ["part-10.parquet", "part-2.parquet", "Z.parquet", "a.parquet", "é.parquet"]
    for name in names:
        _write(folder, name, _table(0, 1))
    for seed in (1, 2, 3):
        shuffled = _ShuffledDir(str(folder))
        shuffled.seed = seed
        listing = _listing.list_folder(shuffled, "*.parquet", "patients")
        assert [p.name for p in listing.parts] == sorted(names, key=str.encode)


def _file(name: str, text: str | None = None) -> Any:
    if text is None:
        return lambda folder: _write(folder, name, _table(100, 1))
    return lambda folder: (folder / name).write_text(text)


def _dir(name: str) -> Any:
    return lambda folder: (folder / name).mkdir()


def _link(name: str, target: str) -> Any:
    return lambda folder: (folder / name).symlink_to(folder / target)


# A code for a child that refuses the folder; a count of unmatched files for one that does not.
_CHILDREN: list[tuple[Any, str | int]] = [
    (_dir("_delta_log"), "parts_not_plain"),
    (_dir(".hoodie"), "parts_not_plain"),
    (_dir("_temporary"), "parts_not_plain"),
    (_file("_temporary"), "parts_not_plain"),
    (_dir("dt=2026-01-01"), "parts_has_subfolder"),
    (_dir("dir.parquet"), "parts_has_subfolder"),
    (_link("link.parquet", "part-000.parquet"), "parts_not_regular"),
    (_link("gone.parquet", "nowhere"), "parts_not_regular"),
    (lambda folder: os.mkfifo(folder / "pipe.parquet"), "parts_not_regular"),
    (_file("empty.parquet", ""), "parts_unreadable"),
    (_file("text.parquet", "not parquet"), "parts_unreadable"),
    (_file("_SUCCESS"), 0),
    (_file("_metadata"), 0),
    (_file(".hidden.parquet"), 0),
    (_dir(".spark-staging"), 0),
    (_file("notes.txt"), 1),
    (_file("PART.PARQUET"), 1),
    (_link("latest", "part-000.parquet"), 1),
]


@pytest.mark.parametrize(("make", "expected"), _CHILDREN)
def test_what_is_a_part(tmp_path: Path, make: Any, expected: str | int) -> None:
    folder, whole = _folder(tmp_path)
    make(folder)
    if isinstance(expected, str):
        _refused(_open(folder).footer_facts, expected)
        return
    assert _open(folder).to_table().equals(whole)
    assert (len(_list(folder).parts), _list(folder).unmatched) == (4, expected)


def test_pattern_matches_the_whole_name(tmp_path: Path) -> None:
    folder = tmp_path / "secret_folder"
    every = ["a1.parquet", "a[1].parquet", "b.pq"]
    for name in every:
        _write(folder, name, _table(0, 1))
    for pattern, names in [
        ("*", every),
        ("a?.parquet", ["a1.parquet"]),
        ("a[1].parquet", ["a[1].parquet"]),
        ("*.pq", ["b.pq"]),
        ("a*", every[:2]),
    ]:
        assert [p.name for p in _list(folder, pattern).parts] == names, pattern


def test_the_folder_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder, whole = _folder(tmp_path)
    (tmp_path / "current").symlink_to(folder)
    assert _open(tmp_path / "current").to_table().equals(whole)
    _refused(_open(folder, "*.none").footer_facts, "parts_no_parts")
    for path in (folder / "part-000.parquet", tmp_path / "secret_folder_missing"):
        _refused(_open(path).footer_facts, "parts_not_folder")
    monkeypatch.setattr(_listing, "MAX_PARTS", 3)
    _refused(_open(folder).footer_facts, "parts_too_many")
    monkeypatch.setattr(_listing, "MAX_PARTS", 4)
    assert _open(folder).num_rows == 9


@pytest.mark.parametrize(
    ("owner", "name", "error", "code"),
    [
        (os, "scandir", PermissionError, "parts_unreadable"),
        (os, "scandir", FileNotFoundError, "parts_not_folder"),
        (pq, "ParquetFile", PermissionError, "parts_unreadable"),
        (pq, "ParquetFile", MemoryError, None),
    ],
)
def test_a_failing_system_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    owner: Any,
    name: str,
    error: type[BaseException],
    code: str | None,
) -> None:
    folder, _ = _folder(tmp_path)

    def fail(*_args: object, **_kwargs: object) -> Any:
        raise error(13, "denied", str(folder))

    monkeypatch.setattr(owner, name, fail)
    if code is None:  # a resource failure keeps its type
        with pytest.raises(error):
            _open(folder).footer_facts()
    else:
        _refused(_open(folder).footer_facts, code)


def test_part_name_that_is_not_utf8(tmp_path: Path) -> None:
    folder, whole = _folder(tmp_path)
    data = (folder / "part-000.parquet").read_bytes()
    Path(os.fsdecode(os.path.join(os.fsencode(folder), b"\xff.txt"))).write_bytes(data)
    assert _open(folder).to_table().equals(whole)
    Path(os.fsdecode(os.path.join(os.fsencode(folder), b"\xff.parquet"))).write_bytes(data)
    assert "UTF-8" in _refused(_open(folder).footer_facts, "parts_unreadable")


# -- the schema rule ------------------------------------------------------------------------

_BASE = pa.table({"secret_col": pa.array([1, 2], pa.int64()), "b": pa.array(["x", "y"])})
_NAMED_INDEX = pd.DataFrame({"a": [1]}, index=pd.Index([5], name="k"))


def _with(column: pa.Array, name: str = "secret_col") -> pa.Table:
    return _BASE.set_column(_BASE.column_names.index(name), name, column)


def _framed(data: dict[str, Any]) -> pa.Table:
    return pa.Table.from_pandas(pd.DataFrame(data))


_REQUIRED = pa.schema([pa.field("secret_col", pa.int64(), nullable=False), ("b", pa.string())])
_DIFFERENT: dict[str, tuple[pa.Table, pa.Table]] = {
    "name": (_BASE, _BASE.rename_columns(["other", "b"])),
    "case": (_BASE, _BASE.rename_columns(["Secret_col", "b"])),
    "count": (_BASE, _BASE.drop_columns(["b"])),
    "order": (_BASE, _BASE.select(["b", "secret_col"])),
    "narrower": (_BASE, _with(pa.array([1, 2], pa.int32()))),
    "large": (_BASE, _with(pa.array(["x", "y"], pa.large_string()), "b")),
    "required": (_BASE, _BASE.cast(_REQUIRED)),
    "dictionary": (_BASE, _with(pa.array(["x", "y"]).dictionary_encode(), "b")),
    "null_type": (_BASE, _with(pa.nulls(2))),
    "pandas_types": (_framed({"a": pd.array([1], "Int64")}), _framed({"a": [1]})),
    "pandas_index": (pa.Table.from_pandas(_NAMED_INDEX), _framed({"a": [1], "k": [5]})),
    "pandas_absent": (_framed({"a": [1]}), _framed({"a": [1]}).replace_schema_metadata(None)),
}


@pytest.mark.parametrize("swap", [False, True])
@pytest.mark.parametrize("kind", sorted(_DIFFERENT))
def test_schema_difference_refuses_before_any_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, swap: bool
) -> None:
    pair = _DIFFERENT[kind]
    folder = _parts(tmp_path, *(pair[::-1] if swap else pair))
    reads: list[str] = []
    for owner, name in [
        (pq.ParquetFile, "iter_batches"),
        (pq.ParquetFile, "read_row_group"),
        (pq.ParquetFile, "read_row_groups"),
        (pq.ParquetFile, "read"),
        (pq, "read_table"),
    ]:

        def count(*_args: Any, _name: str = name, **_kwargs: Any) -> Any:
            reads.append(_name)
            raise AssertionError("a row was read")

        monkeypatch.setattr(owner, name, count)
    for read in (
        lambda s: s.footer_facts(),
        lambda s: list(s.iter_batches(1)),
        lambda s: s.open_batches(1),
        lambda s: s.to_table(),
    ):
        message = _refused(functools.partial(read, _open(folder)), "parts_schema_mismatch")
    assert reads == []
    assert "part 2 of 2" in message
    assert ("typed schema" in message) is (kind == "null_type")


def test_accepted_differences(tmp_path: Path) -> None:
    """All-null values, zero rows, metadata, and a type every part states as null."""
    first = _BASE.append_column("n", pa.nulls(2)).replace_schema_metadata({"who": "first"})
    later = pa.table(
        [pa.nulls(2, pa.int64()), pa.array(["z", None]), pa.nulls(2)],
        schema=pa.schema(
            [
                pa.field("secret_col", pa.int64(), metadata={"k": "v"}),
                pa.field("b", pa.string()),
                pa.field("n", pa.null()),
            ],
            metadata={"who": "second"},
        ),
    )
    source = _open(_parts(tmp_path, first, later, first.slice(0, 0)))
    assert source.to_table().num_rows == 4
    for read in (source.to_table(), *source.iter_batches(3)):
        assert read.schema.equals(first.schema, check_metadata=True)


def test_range_index_size_does_not_count(tmp_path: Path) -> None:
    whole = pd.DataFrame({"a": [1, 2, 3, 4, 5], "b": list("abcde")})
    halves = (whole.iloc[:2], whole.iloc[2:].reset_index(drop=True))
    source = _open(_parts(tmp_path, *map(pa.Table.from_pandas, halves)))
    single = LazySource(_write(tmp_path, "one.parquet", pa.Table.from_pandas(whole)))
    assert source.schema.equals(single.schema, check_metadata=True)
    assert source.to_table().equals(single.to_table(), check_metadata=True)
    pd.testing.assert_frame_equal(source.to_table().to_pandas(), whole)


# -- many parts and facts -------------------------------------------------------------------

_LIMITED = textwrap.dedent(
    """
    import resource, sys
    from decoy_engine.profile.parts import parts_source
    source = parts_source(sys.argv[1], "*.parquet", table="t")
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    assert source.num_rows == 2000
    print([b.num_rows for b in source.iter_batches(500)])
    print([b.num_rows for b in source.open_batches(700).batches])
    print(source.to_table().num_rows)
    """
)


@pytest.mark.skipif(sys.platform == "win32", reason="needs RLIMIT_NOFILE")
def test_two_thousand_parts_under_a_small_file_limit(tmp_path: Path) -> None:
    folder = tmp_path / "secret_folder"
    for index in range(2000):
        _write(folder, f"part-{index:05d}.parquet", _table(0, 1))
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


@pytest.mark.parametrize("unknown", [None, 0, 1])
def test_facts_are_those_of_the_parts_together(tmp_path: Path, unknown: int | None) -> None:
    tables = [
        pa.table({"a": pa.array([1, None, 3, 4]), "b": pa.array([None, None, "x", "y"])}),
        pa.table({"a": pa.array([None, 2]), "b": pa.array(["q", None])}),
    ]
    folder = tmp_path / "secret_folder"
    for i, table in enumerate(tables):
        stats = i != unknown
        _write(folder, f"part-{i}.parquet", table, row_group_size=3, write_statistics=stats)
    facts = _open(folder).footer_facts()
    single = LazySource(_write(tmp_path, "one.parquet", pa.concat_tables(tables))).footer_facts()
    assert facts.num_rows == single.num_rows
    assert facts.schema.equals(single.schema, check_metadata=True)
    counts = dict(single.null_counts) if unknown is None else {"a": None, "b": None}
    assert _open(folder).column_null_counts() == counts == dict(facts.null_counts)
    groups = [
        metadata.row_group(i)
        for metadata in map(pq.read_metadata, sorted(folder.iterdir()))
        for i in range(metadata.num_row_groups)
    ]
    assert facts.row_groups == len(groups) == 3
    assert facts.max_row_group_rows == 3
    assert facts.max_row_group_bytes == max(group.total_byte_size for group in groups)


# -- the pin --------------------------------------------------------------------------------


def _replace(folder: Path) -> None:
    _write(folder.parent, "swap.parquet", _table(3, 5)).rename(folder / "part-002.parquet")


def _link_over(folder: Path) -> None:
    (folder / "part-002.parquet").unlink()
    (folder / "part-002.parquet").symlink_to(folder / "part-000.parquet")


def _empty(folder: Path) -> None:
    for path in folder.iterdir():
        path.unlink()


_CHANGES: dict[str, Any] = {
    "added": _file("part-0005.parquet"),
    "appended": _file("part-999.parquet"),
    "removed": lambda folder: (folder / "part-002.parquet").unlink(),
    "replaced": _replace,
    "renamed": lambda f: (f / "part-002.parquet").rename(f / "part-800.parquet"),
    "linked_over": _link_over,
    "emptied": _empty,
    "folder_gone": lambda folder: (_empty(folder), folder.rmdir()),
    "subfolder": _dir("sub"),
}
_READS: dict[str, Any] = {
    "facts": lambda s: s.footer_facts(),
    "batches": lambda s: list(s.iter_batches(2)),
    "open": lambda s: s.open_batches(2),
    "table": lambda s: s.to_table(),
    "schema": lambda s: s.schema,
    "cached": lambda s: s.cached_facts(),
}


@pytest.mark.parametrize("change", _CHANGES)
@pytest.mark.parametrize("read", _READS)
def test_a_change_between_two_reads_refuses(tmp_path: Path, change: str, read: str) -> None:
    folder, _ = _folder(tmp_path)
    source = _open(folder)
    source.footer_facts()
    _CHANGES[change](folder)
    for _ in range(2):  # the pin is never taken again
        _refused(lambda: _READS[read](source), "lazy_source_changed")


@pytest.mark.parametrize("change", _CHANGES)
@pytest.mark.parametrize("opened", [False, True])
def test_a_change_during_a_stream_refuses(tmp_path: Path, change: str, opened: bool) -> None:
    folder, _ = _folder(tmp_path)
    source = _open(folder)
    batches = source.open_batches(2).batches if opened else source.iter_batches(2)
    next(batches)
    _CHANGES[change](folder)
    _refused(lambda: list(batches), "lazy_source_changed")


def test_a_change_after_the_last_batch_refuses_the_end(tmp_path: Path) -> None:
    folder, _ = _folder(tmp_path, (2, 2))
    batches = _open(folder).iter_batches(2)
    next(batches), next(batches)
    _CHANGES["appended"](folder)
    _refused(lambda: next(batches), "lazy_source_changed")


@pytest.mark.parametrize(("name", "read"), [("read_table", "table"), ("ParquetFile", "facts")])
def test_a_change_while_a_part_is_read_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, read: str
) -> None:
    folder, _ = _folder(tmp_path)
    source = _open(folder)
    if read == "table":
        source.footer_facts()
    real = getattr(pq, name)

    def change(*args: Any, **kwargs: Any) -> Any:
        out = real(*args, **kwargs)
        _CHANGES["appended"](folder)
        return out

    monkeypatch.setattr(pq, name, change)
    _refused(lambda: _READS[read](source), "lazy_source_changed")


@pytest.mark.parametrize("read", ["facts", "batches", "table"])
def test_a_part_moved_away_and_back_is_not_read_unseen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, read: str
) -> None:
    """Another file stands at part 3 while it is read; every listing sees the pinned one."""
    folder, _ = _folder(tmp_path)
    source = _open(folder)
    if read != "facts":
        source.footer_facts()
    part, aside = folder / "part-002.parquet", tmp_path / "aside"
    listing = [False]
    real_list = _listing.LocalPartsFolder.list_parts
    real_open = LocalDirHandle.open_file

    def list_parts(self: Any, access: Any) -> Any:
        listing[0] = True
        try:
            return real_list(self, access)
        finally:
            listing[0] = False

    def open_file(self: Any, rel: str) -> Any:
        if not listing[0] and rel == part.name:
            part.rename(aside)
            _write(folder, part.name, _table(90, 5))
        elif not listing[0] and aside.exists():
            os.replace(aside, part)
        return real_open(self, rel)

    monkeypatch.setattr(_listing.LocalPartsFolder, "list_parts", list_parts)
    monkeypatch.setattr(LocalDirHandle, "open_file", open_file)
    _refused(lambda: _READS[read](source), "lazy_source_changed")


def test_a_file_that_is_not_a_part_may_change(tmp_path: Path) -> None:
    folder, whole = _folder(tmp_path)
    source = _open(folder)
    source.footer_facts()
    (folder / "notes.txt").write_text("x")
    (folder / "_SUCCESS").touch()
    assert source.to_table().equals(whole)


# -- the file-access policy and structure ---------------------------------------------------


@pytest.mark.skipif(sys.platform != "linux", reason="RootedFileAccess needs openat2")
def test_a_rooted_policy_reads_inside_its_root_and_nowhere_else(tmp_path: Path) -> None:
    inside, whole = _folder(tmp_path / "root")
    outside, _ = _folder(tmp_path / "elsewhere")
    (tmp_path / "root" / "escape").symlink_to(outside)
    fd = os.open(tmp_path / "root", os.O_RDONLY | os.O_DIRECTORY)
    try:
        root = Root("r", fd, frozenset({FileRole.SOURCE}), frozenset({"read", "read_dir"}), "data")
        rooted = RootedFileAccess([root])
        within = Path("data/secret_folder")
        assert _open(within, file_access=rooted).to_table().equals(whole)
        for path in (str(outside), "data/escape", "data/../../elsewhere/secret_folder"):
            with pytest.raises(FileAccessDenied):
                _open(Path(path), file_access=rooted).footer_facts()
        (inside / "part-900.parquet").symlink_to(outside / "part-000.parquet")
        _refused(_open(within, file_access=rooted).footer_facts, "parts_not_regular")
    finally:
        os.close(fd)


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
