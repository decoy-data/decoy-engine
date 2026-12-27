"""Sentry: a keyed draw becomes a day offset only through `draw_size` and `offset_from_index`.

Those two own the rule that a masked date is never the real date (`date_shift`, `bucket_perturb`
and the date spans of `text_mask`). The walk is over the source
tree: in every module that holds date code, a function that reduces a digest or calls an index
draw must size the draw and map the index with the pair. A new draw site that computes
`low + digest % size` by hand fails here.

`windowed_date` places a date in a window around an ANCHOR, and the anchor's own day is a wanted
result, so its draws are outside the rule.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
OWNER = "transforms/date_shift.py"
PAIR = {"draw_size", "offset_from_index"}
INDEX_DRAWS = {"derive_index", "derive_index_batch"}
# A module holds date code when it names one of these.
DATE_WORDS = {"timedelta", "to_timedelta", "shift_typed_days", "shift_date_text", "min_days"}
ANCHOR_WINDOW = {("execution/native/protocol/providers_mask.py", "partitioned_draw")}
DRAW_SITES = {
    ("execution/native/_bucket_perturb_ext.py", "_grouped_offsets"),
    ("transforms/bucket_perturb.py", "_perturb_date"),
    ("execution/_strategies/_date_shift.py", "_offsets"),
    ("execution/native/_date_shift_ext.py", "_derive_offsets"),
    ("execution/native/_draw_site_providers.py", "shift_days"),
    ("transforms/text_mask.py", "_mask_date_shift"),
}


def _names(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.arg):
            found.add(node.arg)
        elif isinstance(node, ast.alias):
            found.add(node.name)
    return found


def _called(tree: ast.AST) -> set[str]:
    calls = [node.func for node in ast.walk(tree) if isinstance(node, ast.Call)]
    return {f.id if isinstance(f, ast.Name) else getattr(f, "attr", "") for f in calls}


def _draws(function: ast.FunctionDef) -> bool:
    called = _called(function)
    reduces = any(
        isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod) for n in ast.walk(function)
    )
    return bool(called & INDEX_DRAWS) or ("from_bytes" in called and reduces)


def date_draws(root: Path) -> dict[tuple[str, str], bool]:
    """(module, function) of each keyed draw in a module with date code, and whether it calls the
    pair."""
    found: dict[tuple[str, str], bool] = {}
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if rel == OWNER or not _names(tree) & DATE_WORDS:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and _draws(node):
                site = (rel, node.name)
                found[site] = found.get(site, True) and _called(node) >= PAIR
    return found


def test_every_date_offset_draw_goes_through_the_pair() -> None:
    draws = date_draws(SRC)
    assert sorted(site for site, ok in draws.items() if not ok and site not in ANCHOR_WINDOW) == []
    assert {site for site, ok in draws.items() if ok} == DRAW_SITES
    assert set(draws) >= ANCHOR_WINDOW


@pytest.mark.parametrize(
    "body",
    [
        "    return low + int.from_bytes(digest[:8], 'big') % (high - low + 1)\n",
        "    return low + derive_index(key, ns, value, pool_size=high - low + 1)\n",
        "    return low + kernel.derive_index_batch(values, pool_size=draw_size(low, high))\n",
    ],
)
def test_a_draw_by_hand_is_found(body: str, tmp_path: Path) -> None:
    (tmp_path / "probe.py").write_text(
        "from datetime import timedelta\ndef offset(digest, low, high):\n" + body, encoding="utf-8"
    )
    assert date_draws(tmp_path) == {("probe.py", "offset"): False}
