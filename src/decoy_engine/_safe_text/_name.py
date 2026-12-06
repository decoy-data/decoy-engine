"""The one rule for a printable table or column name (moved from ``reasons/_record.py``).

``decoy_engine.reasons`` re-exports ``approve_name`` and ``MAX_NAME_LEN`` from here, so the
reason records, the progress events and ``SafeName`` apply the same rule. Stdlib only.
"""

from __future__ import annotations

from decoy_engine._safe_text._locator import NAME_FORBIDDEN

MAX_NAME_LEN = 128
# Windows reserves these with any extension and in any case; COM0 and LPT0 are not reserved.
_WINDOWS_DEVICES = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {f"COM{n}" for n in range(1, 10)}
    | {f"LPT{n}" for n in range(1, 10)}
)


def is_windows_device(name: str) -> bool:
    """Whether ``name`` (a file or folder name) is a Windows device, the one list of them.

    For a name the caller already holds to an ASCII grammar with no space: the superscript
    forms (COM\u00b9, LPT\u00b2) and a stem padded with spaces fail that grammar, so the list
    does not spell them.
    """
    return name.split(".", 1)[0].upper() in _WINDOWS_DEVICES


def approve_name(value: object) -> str | None:
    """``value`` when it is a plausible table/column name, else ``None``.

    Wider than ``approve_ref`` (user data names may hold spaces or unicode) but it still refuses
    anything shaped like a path, a URL or a connection string, control characters and long values.
    """
    if (
        isinstance(value, str)
        and 0 < len(value) <= MAX_NAME_LEN
        and value.isprintable()
        and not NAME_FORBIDDEN.search(value)
    ):
        return value
    return None
