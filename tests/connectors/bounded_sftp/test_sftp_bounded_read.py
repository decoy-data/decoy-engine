"""F25 G7-2 acceptance cases 1 to 9 and 11: a read is bounded, pinned and cleaned up."""

from __future__ import annotations

import io
import stat as stat_lib

import pytest
from _sftp_fakes import PATH, MiB, body
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from decoy_engine.sdk import PermanentError, TransientError

REGULAR_ONLY_REFUSED = [
    stat_lib.S_IFIFO | 0o600,
    stat_lib.S_IFCHR | 0o600,
    stat_lib.S_IFDIR | 0o755,
]


def main_chunks(data: bytes) -> list[bytes]:
    """The chunk list of main's loop: read(1 MiB) until an empty read."""
    buf, out = io.BytesIO(data), []
    while chunk := buf.read(MiB):
        out.append(chunk)
    return out


def read_all(env) -> list[bytes]:
    return list(env.source.open(PATH))


def consume(env) -> tuple[list[bytes], PermanentError]:
    got: list[bytes] = []
    with pytest.raises(PermanentError) as info:
        for piece in env.source.open(PATH):
            got.append(piece)
    return got, info.value


# 1. Parity with main's loop, chunk by chunk.
@settings(
    derandomize=True,
    max_examples=20,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(size=st.integers(min_value=0, max_value=5 * MiB))
@example(size=0)
@example(size=1)
@example(size=MiB - 1)
@example(size=MiB)
@example(size=MiB + 1)
@example(size=3 * MiB + MiB // 2)
def test_parity_with_main_loop(env, size: int) -> None:
    data = body(size)
    env.fs[PATH] = data
    assert read_all(env) == main_chunks(data)


# 2. Per-request bound.
def test_every_ask_is_within_one_mib_and_the_bytes_left(env) -> None:
    size = 2 * MiB + MiB // 4
    env.fs[PATH] = body(size)
    read_all(env)
    asks = [e[1] for e in env.client.ledger if e[0] == "read"]
    assert asks, "non-vacuity: the ledger shows reads"
    left = size
    for n in asks:
        assert n <= MiB and n <= left
        left -= n
    assert sum(asks) == size and left == 0
    assert asks == [MiB, MiB, MiB // 4]


# 3. Total bound: an endless handle yields exactly the size seen at open.
def test_total_is_the_size_seen_at_open(env) -> None:
    size = MiB + 17
    env.fs[PATH] = body(size)

    def endless(handle) -> None:
        handle.infinite = True

    env.client.on_open = endless
    got = read_all(env)
    assert sum(len(c) for c in got) == size
    assert env.client.handles[0].infinite  # non-vacuity


# 4. Append during the read.
def test_append_during_read_is_source_changed(env) -> None:
    env.fs[PATH] = body(2 * MiB + MiB // 2)

    def grow(handle, k: int) -> None:
        if k == 1:
            handle.attrs.st_size += 10
            handle.attrs.st_mtime += 1

    env.client.on_read = grow
    got, err = consume(env)
    assert err.kind == "source_changed"
    assert len(got) == 1  # piece 1 was read after the change and is not yielded


# 5. Truncation.
def test_truncation_is_source_changed(env) -> None:
    env.fs[PATH] = body(2 * MiB + MiB // 2)

    def shrink(handle, k: int) -> None:
        if k == 0:
            handle.truncate_to(MiB + 10)

    env.client.on_read = shrink
    got, err = consume(env)
    assert err.kind == "source_changed"
    assert len(got) == 1


# 6. Same-size rewrite, mtime moved.
def test_same_size_rewrite_is_source_changed(env) -> None:
    env.fs[PATH] = body(MiB + 5)

    def touch(handle, k: int) -> None:
        handle.attrs.st_mtime += 5

    env.client.on_read = touch
    got, err = consume(env)
    assert err.kind == "source_changed" and got == []


# 7. A missing size or mtime at open.
@pytest.mark.parametrize("field", ["st_size", "st_mtime"])
def test_missing_open_attribute_is_source_changed(env, field: str) -> None:
    env.fs[PATH] = body(100)
    env.client.on_open = lambda h: setattr(h.attrs, field, None)
    got, err = consume(env)
    assert err.kind == "source_changed" and got == []
    assert env.client.count("fstat") >= 1  # non-vacuity: the pin was looked at
    assert env.client.count("read") == 0


# 8. Non-regular files.
@pytest.mark.parametrize("mode", REGULAR_ONLY_REFUSED)
def test_non_regular_file_is_refused_before_open(env, mode: int) -> None:
    env.fs[PATH] = body(100)
    env.client.modes[PATH] = mode
    got, err = consume(env)
    assert err.kind == "unexpected" and got == []
    assert env.client.count("stat") == 1  # non-vacuity: the type check ran
    assert env.client.count("file") == 0 and env.client.count("open") == 0
    assert env.client.count("close") == 0


@pytest.mark.parametrize("mode", REGULAR_ONLY_REFUSED)
def test_non_regular_handle_is_refused_before_a_read(env, mode: int) -> None:
    env.fs[PATH] = body(100)
    env.client.handle_modes[PATH] = mode  # the path stat says regular, the handle does not
    got, err = consume(env)
    assert err.kind == "unexpected" and got == []
    assert env.client.count("file") == 1  # non-vacuity: it did open
    assert env.client.count("read") == 0
    assert env.client.handles[0].closed == 1


def test_missing_mode_reads_as_today(env) -> None:
    data = body(MiB + 3)
    env.fs[PATH] = data
    env.client.modes[PATH] = None
    env.client.handle_modes[PATH] = None
    assert b"".join(read_all(env)) == data


# 9. The pin comes from the handle, not from a path stat.
def test_replace_after_open_reads_the_old_file(env) -> None:
    old, new = body(MiB + 9), body(MiB + 9)[::-1]
    env.fs[PATH] = old

    def swap(handle) -> None:
        env.fs[PATH] = new
        env.client.mtimes[PATH] = 1_700_000_999

    env.client.on_open = swap
    assert b"".join(read_all(env)) == old
    assert env.client.count("stat") == 1 and env.client.count("fstat") >= 1


def test_replace_before_open_reads_the_new_file(env) -> None:
    old, new = body(MiB + 9), body(MiB + 9)[::-1]
    env.fs[PATH] = old

    def swap(path: str) -> None:
        env.fs[PATH] = new
        env.client.mtimes[PATH] = 1_700_000_999

    env.client.on_file = swap
    assert b"".join(read_all(env)) == new
    assert env.client.count("stat") == 1 and env.client.count("fstat") >= 1


# 11. Cleanup on every exit.
def test_handle_closed_once_after_a_full_read(env) -> None:
    env.fs[PATH] = body(MiB + 1)
    read_all(env)
    assert [h.closed for h in env.client.handles] == [1]


def test_handle_closed_once_when_the_consumer_stops(env) -> None:
    env.fs[PATH] = body(3 * MiB)
    gen = env.source.open(PATH)
    next(gen)
    gen.close()
    assert [h.closed for h in env.client.handles] == [1]


def test_failing_close_does_not_fail_a_full_read(env) -> None:
    data = body(MiB + 1)
    env.fs[PATH] = data
    env.client.close_raises = OSError("close failed")
    assert b"".join(read_all(env)) == data
    assert env.client.handles[0].closed == 1


@pytest.mark.parametrize("point", ["read", "fstat"])
def test_handle_closed_once_after_a_mid_read_failure(env, point: str) -> None:
    env.fs[PATH] = body(2 * MiB)
    env.client.faults[point] = (1, OSError("boom"))
    with pytest.raises(Exception):
        read_all(env)
    assert [h.closed for h in env.client.handles] == [1]


def test_close_failure_does_not_mask_an_in_flight_error(env) -> None:
    """A timed-out read stays a TransientError even when the close then fails with a
    paramiko protocol error."""
    env.fs[PATH] = body(2 * MiB)
    env.client.faults["read"] = (0, TimeoutError("timed out"))
    env.client.close_raises = env.stub.SFTPError("Garbage packet received")
    with pytest.raises(TransientError) as info:
        read_all(env)
    assert info.value.kind == "transient"
    assert env.client.handles[0].closed == 1


def test_sftp_protocol_error_on_close_after_a_full_read_is_swallowed(env) -> None:
    data = body(MiB + 1)
    env.fs[PATH] = data
    env.client.close_raises = env.stub.SFTPError("Garbage packet received")
    assert b"".join(read_all(env)) == data
