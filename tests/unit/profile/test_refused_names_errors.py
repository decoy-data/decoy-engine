"""The scan, file-access, fixed-width, snapshot and uniqueness errors name no table or column that
the name policy refuses. The place stays, and an ordinary name is shown as before."""

from __future__ import annotations

import copy
import pickle
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine import reasons
from decoy_engine.fileaccess import FileAccessDenied, FileAccessReadError, encode_field_key
from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.generation.pool import raise_uniqueness_impossible
from decoy_engine.profile._fixed_width_reader import read_fixed_width
from decoy_engine.profile._fixed_width_writer import write_fixed_width
from decoy_engine.profiling._snapshot_values import _refuse_raised_cap_on_raw_kinds
from decoy_engine.profiling.scan_set import ScanSourceError, scan_sources

PASSWORD = "made-up-pw-93"
# A secret in the query: the display policy refuses it, and the entry check lets it in.
URL = f"postgres://db.internal:5432/app?password={PASSWORD}"
LONG = "long" * 40  # no forbidden mark, but over the policy's length


@pytest.mark.parametrize(
    ("name", "shown", "attribute"),
    [(URL, "<name>", "<name>"), ("account.id", "'account.id'", "account.id")],
    ids=["refused", "plain"],
)
def test_a_source_that_cannot_be_opened(
    tmp_path: Path, name: str, shown: str, attribute: str
) -> None:
    source = {"type": "file", "format": "csv", "has_header": True, "path": str(tmp_path / "no.csv")}
    with pytest.raises(ScanSourceError) as refused:
        scan_sources({name: source})
    assert str(refused.value).startswith(f"scan of table {shown} failed: ")
    assert refused.value.table == attribute
    assert PASSWORD not in repr(refused.value.__dict__)


_KEYS = [
    (f"sources.{URL}.path", "sources.<name>.path"),
    (f"sources.{URL}.column_names_file", "sources.<name>.column_names_file"),
    (f"targets.{URL}.layout", "targets.<name>.layout"),
    (f"tables.{URL}.columns.id", "tables.<name>.columns.id"),
    (URL, "<name>"),
    ("sources.account.id.path", "sources.account.id.path"),
    ("tables.t.columns.c.reference", "tables.t.columns.c.reference"),
    (f"sources.{LONG}.path", "sources.<name>.path"),
    (f"subset.sources.{LONG}.path", "subset.sources.<name>.path"),
    (f"discovery.tables.{LONG}", "discovery.tables.<name>"),
    (f"targets.t.layout.columns.{LONG}", "targets.t.layout.columns.<name>"),
    (
        f"tables.t.generate_columns.{LONG}.snapshot_file",
        "tables.t.generate_columns.<name>.snapshot_file",
    ),
    (
        f"tables.{LONG}.columns.account.id.code_set.corpus_source",
        "tables.<name>.columns.account.id.code_set.corpus_source",
    ),
    (f"tables.{LONG}", "tables.<name>"),
    (LONG, "<name>"),
    ("sources.a\nb.path", "sources.<name>.path"),
    ("quarantine.output_path", "quarantine.output_path"),
    ("evidence directory", "evidence directory"),
]


@pytest.mark.parametrize(("key", "place"), _KEYS)
def test_a_file_access_refusal_shows_a_safe_place(key: str, place: str) -> None:
    for error in (FileAccessDenied(key), FileAccessReadError(key)):
        for held in (error, copy.copy(error), pickle.loads(pickle.dumps(error))):  # noqa: S301
            assert held.field_key == encode_field_key(key)
            assert held.field_key == place
            assert PASSWORD not in f"{held} {held.args}"


@pytest.mark.parametrize(("name", "shown"), [(URL, "<name>"), ("account.id", "account.id")])
def test_the_uniqueness_refusal(name: str, shown: str) -> None:
    with pytest.raises(Exception) as refused:
        raise_uniqueness_impossible(needed=3, available=2, table=name, column=name)
    assert refused.value.code == reasons.runtime.UNIQUENESS_IMPOSSIBLE
    assert f"{shown}.{shown}: unique values needs 3 " in str(refused.value)
    assert PASSWORD not in f"{refused.value} {refused.value.message}"


@pytest.mark.parametrize(("name", "shown"), [(URL, "<name>"), ("account.id", "'account.id'")])
def test_the_joint_refusal_of_the_snapshot(name: str, shown: str) -> None:
    doc: dict[str, Any] = {
        "joints": [{"columns": [name]}],
        "columns": {name: {"kind": "numeric", "stats": {}}},
    }
    with pytest.raises(Exception) as refused:
        _refuse_raised_cap_on_raw_kinds(doc)
    assert refused.value.message.startswith(f"joint column {shown} has kind numeric; ")
    assert PASSWORD not in f"{refused.value} {refused.value.message}"


def _layout(name: str, kind: str, width: int = 3) -> dict[str, Any]:
    return {"columns": [{"name": name, "start": 0, "width": width, "type": kind}]}


@pytest.mark.parametrize(("name", "shown"), [(URL, "<name>"), ("account.id", "'account.id'")])
def test_the_fixed_width_reader_and_writer(tmp_path: Path, name: str, shown: str) -> None:
    path = tmp_path / "a.txt"
    path.write_text("abc\n")
    with pytest.raises(Exception) as read:
        read_fixed_width(path, _layout(name, "int"))
    assert f"column {shown} " in str(read.value)
    for value, kind in ((pd.Series(["too long"]), "str"), (pd.Series(["x"]), "int")):
        with pytest.raises(Exception) as written:
            write_fixed_width(pd.DataFrame({name: value}), _layout(name, kind), tmp_path / "o.txt")
        assert f"column {shown}" in str(written.value)
        assert PASSWORD not in str(written.value)
    assert PASSWORD not in str(read.value)


@pytest.mark.parametrize(("name", "shown"), [(URL, "<name>"), ("account.id", "account.id")])
@pytest.mark.parametrize("fault", ["missing", "duplicate", "extra"])
def test_the_writer_schema_mismatch(tmp_path: Path, fault: str, name: str, shown: str) -> None:
    layout = _layout(name if fault == "missing" else "a", "str")
    columns = {"missing": ["a"], "duplicate": ["a", name, name], "extra": ["a", name]}[fault]
    frame = pd.DataFrame([["x"] * len(columns)], columns=columns)
    with pytest.raises(Exception) as written:
        write_fixed_width(frame, layout, tmp_path / "o.txt")
    assert f"['{shown}']" in str(written.value)
    assert PASSWORD not in f"{written.value} {written.value.args}"


@pytest.mark.parametrize(
    ("key", "place"),
    [
        (f"tables.{URL}.generate_columns.c.file", "tables.<name>.generate_columns.c.file"),
        ("tables.t.generate_columns.account.id.file", "tables.t.generate_columns.account.id.file"),
    ],
    ids=["refused", "plain"],
)
def test_a_memory_handle(key: str, place: str) -> None:
    handle = MemoryHandle(b"x", key)
    assert handle.display == place
    assert handle.identity() == key
