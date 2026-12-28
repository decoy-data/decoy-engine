"""What a part is: the direct children of a local folder, in part order.

Source patterns: `pyarrow.dataset` discovery ignores names that start with `.` or `_`
(`ignore_prefixes`); a Spark file index matches `pathGlobFilter` against the file name; DuckDB
refuses a pattern that matches no file. Parts are ordered by the bytes of their names, never in
the order the file system returns them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from decoy_engine._safe_text import passes_by_type
from decoy_engine.fileaccess import FileRequest, FileRole
from decoy_engine.io.source_refusals import source_refusal
from decoy_engine.profile._lazy_identity import PartPin, identity_of
from decoy_engine.reasons import config as codes

if TYPE_CHECKING:
    from decoy_engine.fileaccess import DirHandle, FileAccess

MAX_PARTS = 10_000

# A table format's log, whose live rows are not simply its files, and an unfinished write.
_NOT_PLAIN = frozenset({"_delta_log", ".hoodie", "_temporary"})


@dataclass(frozen=True)
class Listing:
    """The parts in order, and how many other files the pattern left out."""

    parts: tuple[PartPin, ...]
    unmatched: int


def _matcher(pattern: str) -> re.Pattern[str]:
    """The whole name, case-sensitive: `*` any run of characters, `?` one, all else literal."""
    wildcards = {"*": ".*", "?": "."}
    return re.compile("".join(wildcards.get(c, re.escape(c)) for c in pattern), re.DOTALL)


def _name_bytes(name: str) -> bytes:
    return name.encode("utf-8", "surrogateescape")


def _is_utf8(name: str) -> bool:
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def list_folder(directory: DirHandle, pattern: str, table: str) -> Listing:
    """The parts of an open folder. Children are judged in name order, so the refusal of a
    folder with several faults does not depend on the file system."""
    matches = _matcher(pattern).fullmatch
    names: list[str] = []
    unmatched = 0
    for entry in sorted(directory.entries(), key=lambda e: _name_bytes(e.name)):
        name = entry.name
        if name in _NOT_PLAIN:
            raise source_refusal(
                codes.SOURCE_FILE_PARTS_NOT_PLAIN,
                table,
                "names a table-format folder or one with an unfinished write",
            )
        if name.startswith((".", "_")):
            continue
        if entry.is_dir(follow_symlinks=False):
            raise source_refusal(
                codes.SOURCE_FILE_PARTS_HAS_SUBFOLDER, table, "names a folder with a subfolder"
            )
        if not matches(name):
            unmatched += 1
            continue
        if not entry.is_file(follow_symlinks=False):
            raise source_refusal(
                codes.SOURCE_FILE_PARTS_NOT_REGULAR,
                table,
                "has a matching name that is a link or not a regular file",
            )
        if not _is_utf8(name):
            raise source_refusal(
                codes.SOURCE_FILE_PARTS_UNREADABLE,
                table,
                "has a part whose file name is not valid UTF-8",
            )
        names.append(name)
    if len(names) > MAX_PARTS:
        raise source_refusal(
            codes.SOURCE_FILE_PARTS_TOO_MANY, table, f"has more than {MAX_PARTS} parts"
        )
    parts = []
    for name in names:
        with directory.open_file(name) as handle:
            status = handle.stat()
        parts.append(PartPin(name, status.st_size, identity_of(status)))
    return Listing(tuple(parts), unmatched)


@dataclass(frozen=True)
class LocalPartsFolder:
    """A local folder, reached only through the file-access policy it is asked with."""

    path: str
    pattern: str
    table: str
    field_key: str

    def open_dir(self, access: FileAccess) -> DirHandle:
        return access.open_dir(FileRequest(FileRole.SOURCE, "read_dir", self.path, self.field_key))

    def list_parts(self, access: FileAccess) -> tuple[tuple[PartPin, ...], int]:
        """The parts as they are now, at least one, and the count of files left out. A policy
        denial passes unchanged."""
        try:
            with self.open_dir(access) as directory:
                listing = list_folder(directory, self.pattern, self.table)
        except (FileNotFoundError, NotADirectoryError):
            refusal = source_refusal(
                codes.SOURCE_FILE_PARTS_NOT_FOLDER,
                self.table,
                "names a path that is not a folder",
            )
        except OSError as exc:
            if passes_by_type(exc):
                raise
            refusal = source_refusal(
                codes.SOURCE_FILE_PARTS_UNREADABLE,
                self.table,
                "names a folder that cannot be listed",
            )
        else:
            if listing.parts:
                return listing.parts, listing.unmatched
            refusal = source_refusal(
                codes.SOURCE_FILE_PARTS_NO_PARTS,
                self.table,
                "has no file that matches its pattern",
            )
        raise refusal
