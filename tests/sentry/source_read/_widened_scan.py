"""W1 scanner: operations that fail or lose range on a widened column (`datetime64[ms]`).

A widened date past year 9999 breaks anything that goes back to Python dates, formats, or casts to
nanoseconds. The scope is the consumers of a read-only frame (`SCOPE`); the conversion functions
in `internal/pandas_compat.py` and `internal/arrow_widening.py` are exempt. Hits are keyed
(file, function, operation). Pure AST.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Mapping
from functools import cache

from tests.sentry.source_read import _scan as scan

WIDENING_MODULE = "internal/arrow_widening.py"
SCOPE = (
    "profile/",
    "profiling/",
    "quality/",
    "verification/",
    "execution/pipeline/post_scan/",
    "detection/",
    "walks/",
    "generation/_fidelity_gate.py",
    scan.CHOKE_POINT,
    WIDENING_MODULE,
)
# Exempt by exact (file, function): a same-named function in the other module is not exempt.
CHOKE_FUNCTIONS = frozenset(
    {
        (WIDENING_MODULE, "widen_columns"),
        (WIDENING_MODULE, "widen_array"),
        (scan.CHOKE_POINT, "_first_failing_column"),
        (scan.CHOKE_POINT, "_projected_meta"),
        (scan.CHOKE_POINT, "arrow_to_frame"),
        (scan.CHOKE_POINT, "arrow_to_series"),
        (scan.CHOKE_POINT, "arrow_to_frame_pair"),
    }
)
METHODS = frozenset({"date", "to_pydatetime", "strftime", "tz_localize", "tz_convert"})
CALLS = frozenset({"cut", "date_range"})  # `pd.cut(`, `pd.date_range(`
NS_TYPES = frozenset({"datetime64[ns]", "M8[ns]", "timedelta64[ns]"})


class _Walker(ast.NodeVisitor):
    def __init__(self, rel: str) -> None:
        self.rel = rel
        self.stack: list[str] = []
        self.out: list[scan.Key] = []

    def _hit(self, kind: str) -> None:
        self.out.append((self.rel, ".".join(self.stack) or "<module>", kind))

    def _scope(self, node: ast.AST) -> None:
        self.stack.append(getattr(node, "name", "?"))
        self.generic_visit(node)
        self.stack.pop()

    visit_FunctionDef = _scope  # noqa: N815
    visit_AsyncFunctionDef = _scope  # noqa: N815
    visit_ClassDef = _scope  # noqa: N815

    def visit_Attribute(self, node: ast.Attribute) -> None:
        inner = node.value
        if node.attr in METHODS and isinstance(inner, ast.Attribute) and inner.attr == "dt":
            self._hit(f"dt.{node.attr}")
        elif node.attr in CALLS and isinstance(inner, ast.Name) and inner.id in ("pd", "pandas"):
            self._hit(f"pd.{node.attr}")
        elif node.attr == "as_unit":
            self._hit("as_unit")
        self.generic_visit(node)

    def visit_Expr(self, node: ast.Expr) -> None:
        if not isinstance(node.value, ast.Constant):  # a bare string is a docstring or comment
            self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if node.value in NS_TYPES:
            self._hit(f"ns:{node.value}")

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        on_dt = isinstance(func, ast.Attribute) and (
            isinstance(func.value, ast.Attribute) and func.value.attr == "dt"
        )
        if isinstance(func, ast.Attribute) and func.attr in METHODS and not on_dt:
            self._hit(func.attr)
        if isinstance(func, ast.Attribute) and func.attr == "to_datetime":
            given = {k.arg: k.value for k in node.keywords}
            coerced = isinstance(given.get("errors"), ast.Constant) and (
                given["errors"].value == "coerce"  # type: ignore[attr-defined]
            )
            if "unit" in given and not coerced:
                self._hit("to_datetime:unit")
        self.generic_visit(node)


@cache
def _file_hits(rel: str, text: str) -> tuple[scan.Key, ...]:
    """One file's hits; cached so a seeded copy of the tree re-reads only the seeded file."""
    tree = ast.parse(text, filename=rel)
    walker = _Walker(rel)
    walker.visit(tree)
    return tuple(k for k in walker.out if (rel, k[1]) not in CHOKE_FUNCTIONS)


def counts(sources: Mapping[str, str]) -> Counter[scan.Key]:
    out: Counter[scan.Key] = Counter()
    for rel in sorted(sources):
        if rel.startswith(SCOPE) or rel in SCOPE:
            out.update(_file_hits(rel, sources[rel]))
    return out
