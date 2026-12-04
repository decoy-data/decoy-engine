"""Parse step for statistical snapshot bytes, shared by every site that holds the bytes.

Value-free by construction: a refusal carries the typed position and, for a JSON syntax error,
the integer line and column, never file content or decoder text.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from decoy_engine import fileaccess, reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Expected,
    Problem,
    Refusal,
    config_position,
    config_refusal,
    read_config,
)
from decoy_engine._error_base import raise_bare
from decoy_engine.contracts import distribution_snapshot as dsc
from decoy_engine.fileaccess import FileRole


def parse_snapshot_json(raw: bytes, *, at: ConfigPosition) -> Any:
    """Parse snapshot bytes as JSON or raise `StatisticalSpecError` (unreadable).

    `at` is where the bytes came from, a typed position (rooted for a complete key such as
    ``generation.snapshots[0]``, relative for a field under the active column). The decode
    errors hold the file (`UnicodeDecodeError.object`, `JSONDecodeError.doc`), so `read_config`
    reads only the integer line and column, and the refusal has no cause or context.
    """
    # Function-local: `_spec` imports this module, and its error class must finish defining first.
    from decoy_engine.generation.statistical._spec import StatisticalSpecError

    def _refuse(refusal: Refusal) -> StatisticalSpecError:
        return StatisticalSpecError(
            code=reasons.plan.STATISTICAL_SNAPSHOT_UNREADABLE, message=refusal.text
        )

    return read_config(lambda: json.loads(raw), at, _refuse)


def _unreadable(refusal: Refusal) -> Any:
    # Function-local for the same reason as in `parse_snapshot_json`.
    from decoy_engine.generation.statistical._spec import StatisticalSpecError

    return StatisticalSpecError(
        code=reasons.plan.STATISTICAL_SNAPSHOT_UNREADABLE, message=refusal.text
    )


def _mismatch(refusal: Refusal) -> Any:
    from decoy_engine.generation.statistical._spec import StatisticalSpecError

    return StatisticalSpecError(
        code=reasons.plan.STATISTICAL_SNAPSHOT_SCHEMA_MISMATCH, message=refusal.text
    )


# `load_snapshot` is the sole `open()` site for a snapshot artifact in this package (guide section
# 4.7 item 3). `load_spec` never calls it: it takes the snapshot the compiler already read and
# pinned. It remains for compile-time callers that must read a path, and for tests building fixtures.
def load_snapshot(path: str) -> tuple[str, dict[str, Any]]:
    """Read + parse a snapshot artifact. Returns `(content_sha256, parsed)`.
    No caching: every call is a fresh read + hash + parse."""
    at_snapshot = config_position("snapshot_file")
    # Reading and parsing run through `read_config`, so the refusal holds a position and no
    # exception text, and has no cause or context.
    raw = read_config(
        lambda: fileaccess.read_all(
            FileRole.SNAPSHOT, path, fileaccess.position_key("snapshot_file")
        ),
        at_snapshot,
        _unreadable,
    )
    digest = hashlib.sha256(raw).hexdigest()
    snap = parse_snapshot_json(raw, at=at_snapshot)
    if not isinstance(snap, dict):
        raise_bare(
            _mismatch(
                config_refusal(
                    at_snapshot,
                    Problem.WRONG_TYPE,
                    expected=Expected.MAPPING,
                    got=snap,
                    hint="The snapshot must be a JSON object at the top level",
                ),
            )
        )
    version = snap.get("schema_version")
    if version not in dsc.ACCEPTED_SCHEMA_VERSIONS:
        raise_bare(
            _mismatch(
                config_refusal(
                    config_position("snapshot_file", "schema_version"),
                    Problem.MISMATCH,
                    expected=Expected.SCHEMA_VERSION,
                    hint="This engine consumes only the accepted schema versions",
                ),
            )
        )
    return digest, snap
