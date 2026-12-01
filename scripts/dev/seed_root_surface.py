"""One-off: write `tests/sentry/baselines/root-surface.json` from the W0 inventory CSV.

Every basis comes from `docs/plans/prop-surface/prop-surface-inventory.csv`, except the three
`arrow_to_*` names (plan decision D-1: contract 3.4 names them). Refuses to overwrite: after the
first write the baseline only shrinks (`scripts/dev/ratchet_check.py`). The root `__all__` is read
from the source text, so the script needs no engine install.
"""

from __future__ import annotations

import ast
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CSV_PATH = ROOT / "docs" / "plans" / "prop-surface" / "prop-surface-inventory.csv"
OUT = ROOT / "tests" / "sentry" / "baselines" / "root-surface.json"
ARROW = ("arrow_to_frame", "arrow_to_frame_pair", "arrow_to_series")


def root_all() -> list[str]:
    tree = ast.parse((ROOT / "src" / "decoy_engine" / "__init__.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "__all__":
            return [e.value for e in node.value.elts]  # type: ignore[attr-defined]
    raise SystemExit("no __all__ in the engine root")


def first_site(cell: str) -> str:
    return cell.split(";")[0].strip()


def reason(row: dict[str, str]) -> str:
    verdict, because = row["verdict"], row["kept_because"].strip()
    note = row["doubtful_note"].strip()
    if verdict == "keep":
        token = because.split()[0].rstrip(";")
        column = "cli_src_consumers" if token.startswith("cli:") else "platform_src_consumers"
        return f"{token} imported at {first_site(row[column])}"
    if verdict == "keep-closure":
        text = "field, parameter or raises edge in the type closure"
        return f"{because} {text}" + (f"; {note}" if note else "")
    if verdict == "keep-contract":
        token, _, rest = because.partition(" ")
        return f"{token} {rest}"
    if verdict == "keep-pairing":
        token, _, rest = because.partition(";")
        return f"{token.strip()} {rest.strip()}"
    if verdict in ("move", "delete"):
        slice_id = re.match(r"W\d", row["slice"])
        if slice_id is None:
            raise SystemExit(f"{row['name']}: slice {row['slice']!r} is not a W-slice")
        text = f"root re-export goes; home {row['home_module']}"
        return f"pending:{slice_id.group(0)} {text}" + (f"; {note}" if note else "")
    raise SystemExit(f"{row['name']}: unknown verdict {verdict!r}")


def main() -> None:
    if OUT.exists():
        raise SystemExit(f"{OUT} exists; the baseline only shrinks after the first write")
    rows = {r["name"]: r for r in csv.DictReader(CSV_PATH.open(encoding="utf-8"))}
    entries: dict[str, str] = {}
    for name in sorted(root_all()):
        if name in ARROW:
            entries[name] = "contract:§3.4 named in contract 3.4, public since 2026-11-24"
        elif name in rows:
            entries[name] = reason(rows[name])
        else:
            raise SystemExit(f"{name} is in __all__ but not in the inventory CSV")
    lines = [
        f'{json.dumps(n)}: {{"reason": {json.dumps(r, ensure_ascii=False)}}}'
        for n, r in entries.items()
    ]
    body = ",\n ".join(lines)
    OUT.write_text(
        '{"sentry_id": "root-surface", "created_in": "W0b", "entries": {\n ' + body + "\n}}\n",
        encoding="utf-8",
    )
    counts = Counter(r.split(":", 1)[0] for r in entries.values())
    print(f"{len(entries)} rows", dict(sorted(counts.items())), file=sys.stderr)


if __name__ == "__main__":
    main()
