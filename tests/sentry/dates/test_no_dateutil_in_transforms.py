"""dateutil stays out of `transforms/`: it reads dates differently from pandas.

The far-date reader once fell back to dateutil for `mixed`, and the two disagreed on `9999Q1`,
`1677-09` and `"1"`. Every format the date operators accept is now explicit and `strptime` reads
it, so nothing under `transforms/` has a reason to import dateutil.
"""

from __future__ import annotations

import ast
from pathlib import Path

TRANSFORMS = Path(__file__).resolve().parents[3] / "src" / "decoy_engine" / "transforms"


def _imports(path: Path) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "import_module":
            names += [a.value for a in node.args if isinstance(a, ast.Constant)]
    return names


def test_no_module_under_transforms_imports_dateutil() -> None:
    offenders = [
        str(path.relative_to(TRANSFORMS))
        for path in sorted(TRANSFORMS.rglob("*.py"))
        if any(name.split(".")[0] == "dateutil" for name in _imports(path))
    ]
    assert offenders == []
