"""The one rule for a printable table or column name (moved from ``reasons/_record.py``).

``decoy_engine.reasons`` re-exports ``approve_name`` and ``MAX_NAME_LEN`` from here, so the
reason records, the progress events and ``SafeName`` apply the same rule. Stdlib only.
"""

from __future__ import annotations

import re

_NAME_FORBIDDEN = re.compile(r"[/\\;=@]|://")
# The two characters of ``_NAME_FORBIDDEN`` that mark a connection string. The path rules reject
# them too; a test checks that they stay inside ``_NAME_FORBIDDEN``.
CONNECTION_CHARS = re.compile(r"[;=]")
MAX_NAME_LEN = 128


def approve_name(value: object) -> str | None:
    """``value`` when it is a plausible table/column name, else ``None``.

    Wider than ``approve_ref`` (user data names may hold spaces or unicode) but it still refuses
    anything shaped like a path, a URL or a connection string, control characters and long values.
    """
    if (
        isinstance(value, str)
        and 0 < len(value) <= MAX_NAME_LEN
        and value.isprintable()
        and not _NAME_FORBIDDEN.search(value)
    ):
        return value
    return None
