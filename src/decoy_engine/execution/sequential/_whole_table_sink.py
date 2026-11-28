"""The probe that tells a transactional writer from a plain callable on a whole-table call."""

from __future__ import annotations


def is_whole_table_sink(sink: object) -> bool:
    """True if `sink` has callable `write`, `commit` and `abort`.

    The one decision for a transactional writer on a whole-table call: sequential execution and
    resident delivery both ask it, so a callable that lacks any of the three (or carries them as
    non-callable attributes) is a plain callable on both routes and receives every table through
    the call. `write_batches` is not part of it: only the out-of-core runner calls it.
    """
    return all(callable(getattr(sink, name, None)) for name in ("write", "commit", "abort"))
