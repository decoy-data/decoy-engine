"""The one reader for a sentry whose baseline JSON is its only allowlist.

Mirrors the CLI's ``load_allowlist``. It sits beside the ratchet checker, not inside it: the
checker reads every input through ``ratchet/_integrity.py`` (``test_reader_guard.py``), while a
sentry that consumes its own baseline reads it here, through the checker's own parsers, so a
wrong type or a duplicate key fails the same way.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from tests.sentry._ratchet import REGISTRY, parse_baseline, parse_registry

ROOT = Path(__file__).resolve().parents[2]


def load_allowlist(sentry_id: str, root: Path | None = None) -> dict[str, dict[str, Any]]:
    """The entries of the baseline the registry names for ``sentry_id``: ``{key: entry}``."""
    base = root if root is not None else ROOT
    registered, _ = parse_registry(tomllib.loads((base / REGISTRY).read_text(encoding="utf-8")))
    parsed = parse_baseline((base / registered[sentry_id]).read_text(encoding="utf-8"))
    return {k: dict(e) for k, e in parsed.reasons.items() if isinstance(e, dict)}
