"""Write the X17 golden lines: one default-export record line per writable kind.

Run once on the base engine, from the repo root:
``python -m tests.unit.records._capture_export_parity``. The lines must not be recaptured after a
change to the export, or the parity test proves nothing.
"""

from __future__ import annotations

from tests.unit.records._export_kinds import BUILDERS, PARITY, export


def main() -> None:
    PARITY.mkdir(parents=True, exist_ok=True)
    kinds = sorted(BUILDERS)
    lines = export([BUILDERS[k]() for k in kinds])
    for kind, line in zip(kinds, lines[1:], strict=True):
        (PARITY / f"{kind}.jsonl").write_bytes(line)


if __name__ == "__main__":
    main()
