"""Base for file-backed `ProfileSource`s that open their file through a file-access policy."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from decoy_engine import fileaccess
from decoy_engine._safe_text import SafeText
from decoy_engine.fileaccess import FileAccess, FileHandle, FileRequest, FileRole
from decoy_engine.profile._lazy_identity import unchanged_check


class _PolicyBound:
    """What a file source needs to ask the policy it was built under for its file."""

    path: Path
    access: FileAccess | None
    field_key: str

    def _handle(self) -> FileHandle:
        if self.access is None:  # pragma: no cover - set in __post_init__
            raise fileaccess.FileAccessUnavailable(SafeText.const("no file access policy"))
        return self.access.open_read(
            FileRequest(FileRole.SOURCE, "read", str(self.path), self.field_key)
        )

    def unchanged_check(self, table: str, detail: str) -> Callable[[], None]:
        """Take the file's identity now and return the check, for a caller that reads the file
        more than once through this source."""
        return unchanged_check(table, self._handle, detail)
