"""The one place a file-backed lazy source checks that its file is still the one it described.

A lazy source reads a file twice: once for the routing facts and once for the batches. A file
replaced or edited in between would be routed on one file and read as another. The identity
(device, inode, size, mtime) is taken around the counting pass and again when the batch read
ends; any change is refused with `runtime.lazy_source_changed`. `LazyFileIdentity` holds that
protocol and the fact cache, so a backend supplies only `_measure()` (its facts for one file)
and cannot skip or reword a check. The sentry `test_lazy_identity_single_path` keeps backends
from carrying their own copy.

`SetPin` is the form of that identity for a source that is a set of files. The pin is every
part's name, size and identity as one listing gave them; it is taken once and never replaced,
and a later listing that differs is the same refusal (pattern: a Spark file index fixes its
file list when it is built).

A Parquet file has a footer and no fact cache, so its form is `hold_to_pin`: every handle the
source opens is compared with the pinned one (`FooterPin`).

`check_batch_rows` is the one validator of the batch size every lazy backend accepts.
"""

from __future__ import annotations

import numbers
from collections.abc import Hashable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from decoy_engine._execution_error import lazy_source_changed
from decoy_engine.errors import PipelineValidationError

if TYPE_CHECKING:
    import os
    from collections.abc import Callable

    from decoy_engine.fileaccess import FileHandle
    from decoy_engine.profile._readers import FooterFacts

_Identity = tuple[int, int, int, int]


def identity_of(st: os.stat_result) -> _Identity:
    """The identity of one local file from its status."""
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def file_identity(open_handle: Callable[[], FileHandle]) -> _Identity:
    """(device, inode, size, mtime) of the file behind `open_handle`, from one status call."""
    with open_handle() as handle:
        return identity_of(handle.stat())


def unchanged_check(
    table: str, open_handle: Callable[[], FileHandle], detail: str
) -> Callable[[], None]:
    """Take the file's identity now and return the check that it is still the same, for a
    caller that reads one file more than once."""
    identity = file_identity(open_handle)

    def verify() -> None:
        if file_identity(open_handle) != identity:
            raise lazy_source_changed(table, detail)

    return verify


def check_batch_rows(batch_rows: object) -> int:
    """`batch_rows` as an `int`, or `ValueError`. A bool, a float (NaN and inf included), a
    string, `None` and anything below 1 are refused, so a bad size fails at the call and never
    reads as a whole-file batch or as no rows."""
    if (
        isinstance(batch_rows, bool)
        or not isinstance(batch_rows, numbers.Integral)
        or batch_rows < 1
    ):
        raise ValueError(f"batch_rows must be an int >= 1, got {batch_rows!r}")
    return int(batch_rows)


def hold_to_pin(pin: dict[str, _Identity], table: str, handle: FileHandle) -> FileHandle:
    """The pin of one footer-backed file: `handle`, when it is the file first opened under
    `pin`. Taken once and never replaced; a different file closes the handle and refuses.
    A path with no file is left to the read to report, unless a file was pinned."""
    try:
        try:
            found = identity_of(handle.stat())
        except FileNotFoundError:
            if not pin:
                return handle
        else:
            if pin.setdefault("identity", found) == found:
                return handle
        raise lazy_source_changed(table, "the file was replaced or changed")
    except BaseException:
        handle.close()
        raise


class FooterPin:
    """The base of `LazySource`: one object reads one file.

    The first facts read (`footer_facts`, `schema`, `num_rows`, `column_null_counts`) or
    `unchanged_check` pins the file; after it every read of another file, or of the file changed
    since, is refused. A data read alone does not pin: it only ends on the file it started on.
    Make a new source after the file was rewritten. `pins=False` is for a source made for one
    read."""

    pins: bool
    _pin: dict[str, _Identity]
    field_key: str

    if TYPE_CHECKING:

        def _handle(self) -> FileHandle: ...

    def _pinned(self, pin: dict[str, _Identity] | None = None) -> FileHandle:
        """An open handle held to `pin`, which is the object's own unless a data read passes
        its copy."""
        return self._held(self._pin if pin is None else pin, self._handle())

    def _held(self, pin: dict[str, _Identity], handle: FileHandle) -> FileHandle:
        return hold_to_pin(pin, self.field_key, handle) if self.pins else handle

    def unchanged_check(self, table: str, detail: str) -> Callable[[], None]:
        """Pin now and return the check, for a caller that reads through this source more
        than once."""
        return unchanged_check(table, self._pinned, detail)


class LazyFileIdentity:
    """Mixin for a `LazySource` backed by one local file with no footer to read facts from.

    The subclass defines `_measure()`; `footer_facts()`, `_count_pass()` and `_open_facts()`
    are the shared protocol. Put it before `LazySource` in the bases."""

    table: str
    _seen: dict[str, Any]

    if TYPE_CHECKING:

        def _handle(self) -> FileHandle: ...

    def _measure(self) -> FooterFacts:
        """The facts for the file as it is now. Implemented by the backend."""
        raise NotImplementedError

    def _identity(self) -> _Identity:
        return file_identity(self._handle)

    def footer_facts(self) -> FooterFacts:
        """Routing calls this several times, so the snapshot is reused while a single stat says
        the file is the one it describes; otherwise one pass refreshes it. Nothing else
        refreshes the snapshot."""
        return self.cached_facts() or self._count_pass()

    def cached_facts(self) -> FooterFacts | None:
        """The snapshot when one stat says the file is the one it describes, else `None`. It
        never runs a counting pass, so a caller that must not read the file can ask."""
        if "facts" in self._seen and self._identity() == self._seen["identity"]:
            facts: FooterFacts = self._seen["facts"]
            return facts
        return None

    def _count_pass(self) -> FooterFacts:
        """`_measure()` between two identity reads."""
        before = self._identity()
        facts = self._measure()
        if self._identity() != before:
            raise lazy_source_changed(self.table, "the file changed while its facts were read")
        self._seen["facts"] = facts
        self._seen["identity"] = before
        return facts

    def _open_facts(self) -> tuple[FooterFacts, Callable[[], None]]:
        """The facts for one batch read and the check to run when it ends. The facts are the
        ones routing took when the file is unchanged since, else a file that moved is refused."""
        if "facts" in self._seen and self._identity() != self._seen["identity"]:
            raise lazy_source_changed(self.table, "the file changed since its facts were read")
        facts: FooterFacts = self._seen["facts"] if "facts" in self._seen else self.footer_facts()
        identity: _Identity = self._seen["identity"]

        def verify() -> None:
            if self._identity() != identity:
                raise lazy_source_changed(self.table, "the file changed while it was read")

        return facts, verify


@dataclass(frozen=True)
class PartPin:
    """One part of a set as a listing gave it. `identity` is compared for equality only."""

    name: str
    size: int
    identity: Hashable


class SetPin:
    """The set form of `LazyFileIdentity`: put it before that mixin in the bases.

    The subclass defines `_list_parts()`. The first facts read pins what it returns; from then
    on every identity read lists again and refuses any difference, so the pin is never taken
    again by the same object. `_check_opened()` holds each opened part to its pin, which the
    listings before and after cannot do for a file moved away and back in between."""

    table: str
    _seen: dict[str, Any]

    def _list_parts(self) -> tuple[PartPin, ...]:
        """The parts as they are listed now, in part order. Implemented by the source."""
        raise NotImplementedError

    def _measure(self) -> FooterFacts:
        """The facts of the pinned parts. Implemented by the source."""
        raise NotImplementedError

    def unchanged_check(self, table: str, detail: str) -> Callable[[], None]:
        """Pin the set now and return the check: the parts listed again are the pinned ones."""
        self._seen.setdefault("identity", self._identity())

        def verify() -> None:
            self._identity()

        return verify

    def _identity(self) -> tuple[PartPin, ...]:
        pin: tuple[PartPin, ...] | None = self._seen.get("identity")
        try:
            now = self._list_parts()
        except PipelineValidationError:
            if pin is None:
                raise
        else:
            if pin is None or now == pin:
                return now
        raise lazy_source_changed(self.table, "the set of parts changed")

    def _check_opened(self, part: PartPin, handle: FileHandle) -> None:
        """Refuse when the file behind an open handle is not the pinned part."""
        if identity_of(handle.stat()) != part.identity:
            raise lazy_source_changed(self.table, "a part was replaced while it was read")

    def _count_pass(self) -> FooterFacts:
        pin = self._identity()
        self._seen["identity"] = pin
        facts = self._measure()
        self._identity()
        self._seen["facts"] = facts
        return facts
