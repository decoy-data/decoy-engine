"""A strict policy denies only what the policy decides. A library failure on an authorized
file is a typed read error carrying the config position and nothing else, and memory and
disk-resource failures keep their class so their classifiers still work."""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine.fileaccess import (
    FileAccessDenied,
    FileAccessReadError,
    FileRequest,
    FileRole,
    RootedFileAccess,
)
from decoy_engine.fileaccess._errors import guarded, guarded_iter
from decoy_engine.fileaccess.adapters import arrow, serial


def _handle(rooted: RootedFileAccess, name: str):  # type: ignore[no-untyped-def]
    return rooted.open_read(FileRequest(FileRole.REFERENCE, "read", name, "joint_mask.reference"))


def _assert_clean(exc: BaseException, root_dir: Path) -> None:
    text = f"{exc!s} {exc!r}"
    assert str(root_dir) not in text and "/proc/self/fd" not in text
    assert exc.__cause__ is None and exc.__suppress_context__ and exc.__context__ is None


def test_corrupt_parquet_is_a_read_error_not_a_denial(rooted, root_dir) -> None:  # type: ignore[no-untyped-def]
    (root_dir / "bad.parquet").write_bytes(b"PAR1 not really parquet at all")
    with pytest.raises(FileAccessReadError) as ei:
        arrow.read_table(_handle(rooted, "bad.parquet"))
    assert not isinstance(ei.value, FileAccessDenied)
    assert str(ei.value) == "file could not be read: joint_mask.reference"
    _assert_clean(ei.value, root_dir)


_CANARY = "CANARY-SSN-123456789"


def _walk(exc: BaseException) -> list[str]:
    """Every string a caller can reach from the exception: text, args, notes, cause, context."""
    seen: set[int] = set()
    parts: list[str] = []

    def rec(e: BaseException | None) -> None:
        if e is None or id(e) in seen:
            return
        seen.add(id(e))
        parts.extend([str(e), repr(e), repr(e.args), repr(getattr(e, "__notes__", None))])
        rec(e.__cause__)
        rec(e.__context__)

    rec(exc)
    return parts


@pytest.mark.parametrize("boundary", ["lazy_source_to_table", "reference_table_customer"])
def test_the_pyarrow_24_dataset_text_never_reaches_a_strict_error(
    boundary, rooted, root_dir
) -> None:  # type: ignore[no-untyped-def]
    """pyarrow 24 wraps a malformed-Parquet open in `Error creating dataset. Could not read
    schema from '<path>'...`, which names the file twice. At both engine boundaries the
    E1-0 characterization pins for the ambient policy (R1 `LazySource.to_table`, R4
    `load_table("customer:...")`), a strict policy turns it into the typed read error with
    the config position and nothing else: a value-bearing file name is in no reachable string."""
    from decoy_engine import fileaccess
    from decoy_engine.profile._readers import LazySource
    from decoy_engine.reference_tables._loader import load_table

    name = f"{_CANARY}.parquet"
    (root_dir / name).write_text("x")
    with fileaccess.scope(rooted), pytest.raises(FileAccessReadError) as ei:
        if boundary == "lazy_source_to_table":
            LazySource(Path(name)).to_table()
        else:
            load_table(f"customer:{name}")
    _assert_clean(ei.value, root_dir)
    reachable = " ".join(_walk(ei.value))
    assert _CANARY not in reachable
    assert "Error creating dataset" not in reachable and "Parquet" not in reachable
    assert str(ei.value) in {
        "file could not be read: source.path",
        "file could not be read: joint_mask.reference",
    }


def test_malformed_yaml_and_json_are_read_errors(rooted, root_dir) -> None:  # type: ignore[no-untyped-def]
    (root_dir / "bad.yaml").write_text("a: [unclosed\n  - : :\n")
    (root_dir / "bad.json").write_text("{nope")
    with pytest.raises(FileAccessReadError) as ei:
        serial.yaml_safe_load(_handle(rooted, "bad.yaml"))
    _assert_clean(ei.value, root_dir)
    with pytest.raises(FileAccessReadError) as ej:
        serial.json_load(_handle(rooted, "bad.json"))
    _assert_clean(ej.value, root_dir)


def test_an_undecodable_text_file_is_a_read_error_with_no_byte_in_it(rooted, root_dir) -> None:  # type: ignore[no-untyped-def]
    (root_dir / "latin.txt").write_bytes(b"secret\xff\xfebytes")
    with pytest.raises(FileAccessReadError) as ei:
        serial.read_text(_handle(rooted, "latin.txt"))
    _assert_clean(ei.value, root_dir)
    assert "xff" not in str(ei.value).lower() and "codec" not in str(ei.value)


@pytest.mark.parametrize(
    "exc",
    [MemoryError("out"), pa.ArrowMemoryError("malloc of size 9 failed")],
)
def test_memory_errors_keep_their_class(exc: BaseException) -> None:
    def boom() -> None:
        raise exc

    with pytest.raises(type(exc)):
        guarded("k", True, boom)
    with pytest.raises(type(exc)):
        list(guarded_iter("k", True, _raising_iter(exc)))


def _raising_iter(exc: BaseException):  # type: ignore[no-untyped-def]
    yield 1
    raise exc


@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EDQUOT])
def test_disk_resource_errors_keep_their_class_without_the_filename(code: int) -> None:
    def full() -> None:
        raise OSError(code, os.strerror(code), "/tmp/secret/stage-name")

    with pytest.raises(OSError) as ei:
        guarded("k", True, full)
    assert ei.value.errno == code
    assert ei.value.filename is None and "secret" not in str(ei.value)
    assert ei.value.__cause__ is None


def test_the_engine_oom_classifier_still_recognises_a_strict_failure() -> None:
    from decoy_engine.execution._isolated_common import is_memory_failure

    def boom() -> None:
        raise MemoryError

    with pytest.raises(MemoryError) as ei:
        guarded("k", True, boom)
    assert is_memory_failure(ei.value)


def test_a_denial_from_inside_passes_unchanged_and_stop_iteration_ends_a_loop() -> None:
    def deny_it() -> None:
        raise FileAccessDenied("x")

    with pytest.raises(FileAccessDenied):
        guarded("k", True, deny_it)
    assert list(guarded_iter("k", True, iter([1, 2]))) == [1, 2]


def test_a_library_error_inside_an_iterator_step_is_the_read_error() -> None:
    def gen():  # type: ignore[no-untyped-def]
        yield 1
        raise ValueError("/secret/path/inside/library text")

    got = []
    with pytest.raises(FileAccessReadError) as ei:
        for item in guarded_iter("a.b", True, gen()):
            got.append(item)
    assert got == [1] and "secret" not in str(ei.value)


def test_the_local_policy_leaves_library_errors_alone() -> None:
    def boom() -> None:
        raise ValueError("library text")

    with pytest.raises(ValueError, match="library text"):
        guarded("k", False, boom)


def test_a_non_utf8_secret_file_under_a_strict_policy_leaks_nothing(rooted, root_dir) -> None:  # type: ignore[no-untyped-def]
    from decoy_engine.keyprovider import MaskSecretError, key_provider_from_ref

    (root_dir / "secret.bin").write_bytes(b"abcdef\xfe\xfdSECRETTAIL" + b"z" * 40)
    (root_dir / "secret.bin").chmod(0o600)  # E1: a file: secret must be owner-only
    with pytest.raises(MaskSecretError) as ei:
        key_provider_from_ref("file:secret.bin", file_access=rooted).mask_key()
    exc = ei.value
    text = f"{exc!s} {exc!r}"
    assert "secret.bin" not in text and "SECRETTAIL" not in text and "0xfe" not in text
    assert "global_settings.mask_secret_ref" in text
    assert exc.__cause__ is None and exc.__context__ is None


def test_an_unreadable_secret_under_a_strict_policy_is_a_denial_not_a_path(rooted) -> None:  # type: ignore[no-untyped-def]
    from decoy_engine.keyprovider import key_provider_from_ref

    with pytest.raises(FileAccessDenied) as ei:
        key_provider_from_ref("file:missing.txt", file_access=rooted).mask_key()
    assert "missing.txt" not in str(ei.value)


def _memory_shapes():  # type: ignore[no-untyped-def]
    import duckdb

    return [
        MemoryError("x"),
        pa.ArrowMemoryError("malloc failed"),
        duckdb.OutOfMemoryException("Out of Memory Error: could not allocate block"),
        ValueError("not able to copy ctx"),
        pa.ArrowInvalid("Unknown error: Wrapping 5 failed"),
        OSError(errno.ENOMEM, os.strerror(errno.ENOMEM)),
    ]


@pytest.mark.parametrize("index", range(6))
def test_every_documented_under_cap_failure_shape_survives_a_strict_guard(index: int) -> None:
    """The isolated worker classifies by these shapes (`is_memory_failure`); a strict policy
    must hand the same exception class and text rules through, not a read error."""
    from decoy_engine.execution._isolated_common import is_memory_failure

    exc = _memory_shapes()[index]

    def boom() -> None:
        raise exc

    with pytest.raises(type(exc)) as ei:
        guarded("k", True, boom)
    assert is_memory_failure(ei.value)
    with pytest.raises(type(exc)):
        list(guarded_iter("k", True, _raising_iter(exc)))


def test_an_exception_that_cannot_be_rebuilt_becomes_a_read_error() -> None:
    class OddError(Exception):
        def __init__(self, a: int, b: int) -> None:
            super().__init__("not able to copy ctx SECRET")

    def boom() -> None:
        raise OddError(1, 2)

    with pytest.raises(FileAccessReadError) as ei:
        guarded("k", True, boom)
    assert "SECRET" not in str(ei.value)


def test_a_field_key_is_encoded_once_across_pickle_round_trips() -> None:
    import pickle

    key = "tables.a\nb.columns.c\\d"
    for cls in (FileAccessDenied, FileAccessReadError):
        exc = cls(key)
        once = exc.field_key
        for _ in range(2):
            exc = pickle.loads(pickle.dumps(exc))  # noqa: S301 - round-trips our own object
        assert exc.field_key == once and once in str(exc)


# ---- A1a: one classifier for memory and resource failures (AT-A2) ----

MARK = "zz_marker_7f3a"


def _all_text(exc: BaseException) -> str:
    return f"{exc!s} {exc!r} {exc.args!r} {getattr(exc, 'filename', None)!r}"


def _classify(exc: BaseException):  # type: ignore[no-untyped-def]
    from decoy_engine.fileaccess import classified_failure

    return classified_failure(exc)


def test_the_canonical_memory_text_matches_the_worker_predicate() -> None:
    from decoy_engine.execution._isolated_common import is_memory_failure
    from decoy_engine.fileaccess import MEMORY_TEXT

    assert MEMORY_TEXT == "Unknown error: Wrapping <value> failed"
    assert is_memory_failure(ValueError(MEMORY_TEXT))


def test_an_ordinary_failure_has_no_classification() -> None:
    assert _classify(ValueError(f"bad value {MARK}")) is None
    assert _classify(OSError(errno.ENOENT, MARK)) is None
    assert _classify(FileAccessReadError("k")) is None


@pytest.mark.parametrize(
    "make",
    [
        lambda: ValueError(f"digital envelope routines {MARK}"),
        lambda: pa.ArrowInvalid(f"Unknown error: Wrapping {MARK} failed"),
        lambda: RuntimeError(f"not able to copy ctx {MARK}"),
    ],
    ids=["openssl", "wrapping", "ctx"],
)
def test_text_matched_memory_gets_a_fixed_text_rebuild_of_the_outer_type(make) -> None:  # type: ignore[no-untyped-def]
    from decoy_engine.execution._isolated_common import is_memory_failure
    from decoy_engine.fileaccess import MEMORY_TEXT

    exc = make()
    result = _classify(exc)
    assert result is not None and result.kind == "text_memory"
    assert type(result.fresh) is type(exc) and str(result.fresh) == MEMORY_TEXT
    assert MARK not in _all_text(result.fresh)
    assert is_memory_failure(result.fresh)
    assert result.fresh.__cause__ is None and result.fresh.__context__ is None


def test_an_unrebuildable_text_failure_has_no_fresh_error() -> None:
    from decoy_engine.fileaccess._errors import resurface_scrubbed

    class OddError(Exception):
        def __init__(self, a: int, b: int) -> None:
            super().__init__(f"not able to copy ctx {MARK}")

    exc = OddError(1, 2)
    result = _classify(exc)
    assert result is not None and result.kind == "text_memory" and result.fresh is None
    assert resurface_scrubbed(exc) is None


@pytest.mark.parametrize("kind", ["memory", "duckdb", "arrow"])
def test_typed_memory_is_rebuilt_with_its_own_type_and_fixed_text(kind: str) -> None:
    import duckdb

    from decoy_engine.fileaccess import MEMORY_TEXT

    exc: BaseException = {
        "memory": MemoryError(MARK),
        "duckdb": duckdb.OutOfMemoryException(MARK),
        "arrow": pa.ArrowMemoryError(MARK),
    }[kind]
    result = _classify(exc)
    assert result is not None and result.kind == "typed_memory"
    assert type(result.fresh) is type(exc) and str(result.fresh) == MEMORY_TEXT
    assert MARK not in _all_text(result.fresh)


@pytest.mark.parametrize("link", ["__cause__", "__context__"])
def test_typed_memory_in_the_chain_wins_over_the_outer_error(link: str) -> None:
    from decoy_engine.fileaccess import MEMORY_TEXT

    outer = RuntimeError(f"outer {MARK}")
    setattr(outer, link, MemoryError(MARK))
    result = _classify(outer)
    assert result is not None and result.kind == "typed_memory"
    assert type(result.fresh) is MemoryError and str(result.fresh) == MEMORY_TEXT
    assert result.fresh.__cause__ is None and result.fresh.__context__ is None


@pytest.mark.parametrize("where", ["direct", "__cause__", "__context__"])
def test_enomem_keeps_its_errno_and_loses_the_filename(where: str) -> None:
    from decoy_engine.execution._isolated_common import is_memory_failure

    inner = OSError(errno.ENOMEM, MARK, f"/data/{MARK}.csv")
    if where == "direct":
        exc: BaseException = inner
    else:
        exc = RuntimeError(f"outer {MARK}")
        setattr(exc, where, inner)
    result = _classify(exc)
    assert result is not None and result.kind == "typed_memory"
    fresh = result.fresh
    assert isinstance(fresh, OSError) and fresh.errno == errno.ENOMEM
    assert fresh.strerror == os.strerror(errno.ENOMEM) and fresh.filename is None
    assert MARK not in _all_text(fresh)
    assert is_memory_failure(fresh)


@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EDQUOT])
def test_disk_errors_keep_their_errno_and_are_not_memory(code: int) -> None:
    from decoy_engine.execution._isolated_common import is_memory_failure

    result = _classify(OSError(code, MARK, f"/data/{MARK}.bin"))
    assert result is not None and result.kind == "resource"
    fresh = result.fresh
    assert isinstance(fresh, OSError) and fresh.errno == code
    assert fresh.strerror == os.strerror(code) and fresh.filename is None
    assert MARK not in _all_text(fresh)
    assert not is_memory_failure(fresh)


def test_a_disk_error_in_the_chain_is_not_classified() -> None:
    outer = RuntimeError("outer")
    outer.__cause__ = OSError(errno.ENOSPC, MARK)
    assert _classify(outer) is None


def test_a_typed_member_outranks_a_direct_text_match() -> None:
    exc = ValueError(f"digital envelope routines {MARK}")
    exc.__cause__ = MemoryError(MARK)
    result = _classify(exc)
    assert result is not None and result.kind == "typed_memory"
    assert type(result.fresh) is MemoryError


def test_the_chain_walker_keeps_its_bounds() -> None:
    from decoy_engine.execution._isolated_common import is_memory_failure
    from decoy_engine.fileaccess import typed_memory_member

    member = MemoryError("m")
    a, b = RuntimeError("a"), RuntimeError("b")
    a.__cause__, b.__context__ = b, a  # a cycle
    assert typed_memory_member(a) is None and not is_memory_failure(RuntimeError("x"))
    b.__cause__ = member
    assert typed_memory_member(a) is member and is_memory_failure(a)


def _wrapped(member: BaseException, depth: int) -> BaseException:
    """`member` under `depth` plain wrappers: it is link number `depth + 1` from the head."""
    head = member
    for _ in range(depth):
        nxt = RuntimeError("n")
        nxt.__cause__ = head
        head = nxt
    return head


def test_the_walker_reads_sixteen_links_and_no_more() -> None:
    from decoy_engine.fileaccess import typed_memory_member

    sixteenth, seventeenth = MemoryError("sixteenth"), MemoryError("seventeenth")
    assert typed_memory_member(_wrapped(sixteenth, 15)) is sixteenth
    assert typed_memory_member(_wrapped(seventeenth, 16)) is None


def test_the_walker_prefers_the_context_link_over_the_cause_link() -> None:
    from decoy_engine.fileaccess import typed_memory_member

    cause, context = pa.ArrowMemoryError("cause"), MemoryError("context")
    outer = RuntimeError("outer")
    outer.__cause__, outer.__context__ = cause, context
    assert typed_memory_member(outer) is context


def test_a_keyboard_interrupt_around_memory_error_is_typed_memory() -> None:
    exc = KeyboardInterrupt()
    exc.__context__ = MemoryError(MARK)
    result = _classify(exc)
    assert result is not None and result.kind == "typed_memory"
    assert type(result.fresh) is MemoryError
    assert _classify(KeyboardInterrupt()) is None


@pytest.mark.parametrize("link", ["__cause__", "__context__"])
def test_an_ordinary_outer_error_with_chained_memory_stays_ineligible_for_strict_callers(
    link: str, rooted, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    """The strict rebuild decision is on the OUTER exception only, as on the base: a chained
    MemoryError never makes the outer error keep its class, and `_load_txt` still returns []."""
    from decoy_engine import fileaccess
    from decoy_engine.fileaccess._errors import resurface_scrubbed
    from decoy_engine.internal import faker_setup

    outer = RuntimeError(f"outer {MARK}")
    setattr(outer, link, MemoryError(MARK))
    assert resurface_scrubbed(outer) is None
    with fileaccess.scope(rooted):
        assert fileaccess.keeps_class(outer) is False

        def boom(directory, name):  # type: ignore[no-untyped-def]
            raise outer

        monkeypatch.setattr(faker_setup, "_read_child", boom)
        assert faker_setup._load_txt(object(), "words.txt") == []  # type: ignore[arg-type]


def test_strict_eligibility_is_unchanged_for_the_documented_shapes(rooted) -> None:  # type: ignore[no-untyped-def]
    from decoy_engine import fileaccess
    from decoy_engine.fileaccess._errors import resurface_scrubbed

    class OddError(Exception):
        def __init__(self, a: int, b: int) -> None:
            super().__init__("not able to copy ctx")

    with fileaccess.scope(rooted):
        for exc in _memory_shapes():
            assert fileaccess.keeps_class(exc) is True
        assert fileaccess.keeps_class(OddError(1, 2)) is False
        assert fileaccess.keeps_class(OSError(errno.ENOSPC, "x")) is True
        assert fileaccess.keeps_class(ValueError("plain")) is False
    assert resurface_scrubbed(ValueError("plain")) is None
    assert resurface_scrubbed(OddError(1, 2)) is None
    kept = resurface_scrubbed(pa.ArrowInvalid("Unknown error: Wrapping 5 failed"))
    assert type(kept) is pa.ArrowInvalid


def test_an_errno_error_whose_constructor_refuses_the_errno_form_becomes_a_plain_oserror() -> None:
    class OddOSError(OSError):
        def __init__(self) -> None:
            super().__init__(errno.ENOMEM, MARK)

    result = _classify(OddOSError())
    assert result is not None and result.kind == "typed_memory"
    assert type(result.fresh) is OSError and result.fresh.errno == errno.ENOMEM
    assert MARK not in _all_text(result.fresh)


_COLD_CLASSIFY = """
import sys
{prelude}
import decoy_engine.fileaccess as fa
from decoy_engine.execution import _isolated_common as c
loaded_before = "duckdb" in sys.modules
print("LOADED_BEFORE", loaded_before)
modules_before = set(sys.modules)
got = (
    fa.classified_failure(MemoryError("m")).kind,
    fa.classified_failure(ValueError("digital envelope routines m")).kind,
    c.is_memory_failure(ValueError("digital envelope routines m")),
    c.is_memory_failure(MemoryError("m")),
    c.is_memory_failure(ValueError("plain")),
    fa.classified_failure(ValueError("plain")),
)
print("GOT", got)
print("LOADED_AFTER", "duckdb" in sys.modules)
print("ADDED", sorted(set(sys.modules) - modules_before))
"""


def _cold(prelude: str) -> dict[str, str]:
    import subprocess
    import sys

    out = subprocess.run(  # noqa: S603 - fixed argv, test-owned source
        [sys.executable, "-c", _COLD_CLASSIFY.format(prelude=prelude)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    return {line.split(" ", 1)[0]: line.split(" ", 1)[1] for line in out.stdout.splitlines()}


_COLD_GOT = "('typed_memory', 'text_memory', True, True, False, None)"


def test_classification_never_imports_a_module_on_the_failure_path() -> None:
    """A capped worker has no headroom to load DuckDB when its first failure is classified."""
    seen = _cold("")
    assert seen["GOT"] == _COLD_GOT
    assert seen["LOADED_AFTER"] == seen["LOADED_BEFORE"]
    assert seen["ADDED"] == "[]"


def test_classification_works_when_duckdb_cannot_be_loaded() -> None:
    seen = _cold("sys.modules['duckdb'] = None")
    assert seen["GOT"] == _COLD_GOT


_NATIVE_OOM = """
import sys
import _duckdb
conn = _duckdb.connect()
conn.execute("SET memory_limit='10MB'")
conn.execute("SET threads=1")
try:
    conn.execute("select list(repeat('x', 1000)) from range(2000000)").fetchall()
except BaseException as exc:
    caught = exc
else:
    raise SystemExit("no out-of-memory error was raised")
print("NATIVE", type(caught).__module__, type(caught).__name__)
import decoy_engine.fileaccess as fa
print("WRAPPER_LOADED", "duckdb" in sys.modules)
before = set(sys.modules)
result = fa.classified_failure(caught)
print("KIND", result.kind if result else None)
print("FRESH", type(result.fresh).__name__ if result else None)
print("PREDICATE", fa.is_memory_failure(caught))
print("ADDED", sorted(set(sys.modules) - before))
"""


def test_a_native_duckdb_out_of_memory_error_is_memory_without_the_wrapper() -> None:
    """`_duckdb` raises its own `OutOfMemoryException` while the Python `duckdb` wrapper is not
    loaded; the classifier must still call it memory and import nothing."""
    import subprocess
    import sys

    out = subprocess.run(  # noqa: S603 - fixed argv, test-owned source
        [sys.executable, "-c", _NATIVE_OOM],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert out.returncode == 0, out.stderr[-2000:] + out.stdout[-500:]
    seen = dict(line.split(" ", 1) for line in out.stdout.splitlines())
    assert seen["NATIVE"] == "_duckdb OutOfMemoryException"
    assert seen["WRAPPER_LOADED"] == "False"
    assert seen["KIND"] == "typed_memory" and seen["PREDICATE"] == "True"
    assert seen["FRESH"] == "OutOfMemoryException"
    assert seen["ADDED"] == "[]"


# ---- S2a-0 (AT-0): a marked cell never reaches a strict reader's error text ----

_MARKED_CELL = f"digital envelope routines {_CANARY}"


def test_a_strict_reader_rebuilds_a_marked_cast_around_the_fixed_text() -> None:
    from decoy_engine.execution._isolated_common import is_memory_failure
    from decoy_engine.fileaccess import MEMORY_TEXT

    def cast_marked() -> object:
        return pa.array([_MARKED_CELL]).cast(pa.int64())

    with pytest.raises(pa.ArrowInvalid) as raw:
        cast_marked()
    assert _CANARY in str(raw.value) and is_memory_failure(raw.value), "non-vacuity"
    with pytest.raises(pa.ArrowInvalid) as ei:
        guarded("k", True, cast_marked)
    assert str(ei.value) == MEMORY_TEXT and is_memory_failure(ei.value)
    reachable = " ".join(_walk(ei.value))
    assert _CANARY not in reachable and "digital envelope" not in reachable.replace(MEMORY_TEXT, "")
    assert ei.value.__cause__ is None and ei.value.__context__ is None


def test_the_same_cast_without_a_marker_is_the_ordinary_read_error() -> None:
    from decoy_engine.execution._isolated_common import is_memory_failure

    def cast_plain() -> object:
        return pa.array([f"plain {_CANARY}"]).cast(pa.int64())

    with pytest.raises(FileAccessReadError) as ei:
        guarded("k", True, cast_plain)
    assert not is_memory_failure(ei.value)
    assert _CANARY not in " ".join(_walk(ei.value))
