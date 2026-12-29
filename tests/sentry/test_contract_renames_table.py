"""The contract's public renames table keeps its shape and its symbols resolve (S7c).

Section 1 of `docs/compatibility-contract.md` owns the table. A `symbol` row names dotted import
paths: every new path must import, every old path must not.
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path

from tests.sentry.test_no_residual_removed_surface import RETIRED_NAME

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "docs" / "compatibility-contract.md"
COLUMNS = ["old", "new", "kind", "since", "note"]
KINDS = {"symbol", "wire key", "config key", "reason code", "CLI-visible label"}
BLOCK = re.compile(r"<!-- renames-table:start -->\n(.*?)<!-- renames-table:end -->", re.S)


def _rows() -> list[dict[str, str]]:
    block = BLOCK.search(CONTRACT.read_text(encoding="utf-8"))
    assert block, "renames table markers missing from the contract"
    lines = [ln for ln in block.group(1).splitlines() if ln.startswith("|")]
    header = [c.strip() for c in lines[0].strip("|").split("|")]
    assert header == COLUMNS, header
    rows = [[c.strip() for c in ln.strip("|").split(" | ")] for ln in lines[2:]]
    assert all(len(r) == len(COLUMNS) for r in rows)
    return [dict(zip(COLUMNS, r, strict=True)) for r in rows]


def _names(cell: str) -> list[str]:
    return re.findall(r"`([^`]+)`", cell)


def _resolves(path: str) -> bool:
    parts = path.split(".")
    for i in range(len(parts), 0, -1):
        try:
            obj = importlib.import_module(".".join(parts[:i]))
        except ImportError:
            continue
        for attr in parts[i:]:
            if not hasattr(obj, attr):
                return False
            obj = getattr(obj, attr)
        return True
    return False


def test_table_shape() -> None:
    rows = _rows()
    assert len(rows) >= 12 and {f"run_{RETIRED_NAME}: true", f"{RETIRED_NAME}.scan"} <= {
        n for r in rows for n in _names(r["old"])
    }
    for r in rows:
        assert r["kind"] in KINDS, r
        assert re.fullmatch(r"\d+\.\d+\.\d+", r["since"]), r
        assert _names(r["old"]) and _names(r["new"]), r
        assert r["note"], r


def test_symbol_rows_resolve() -> None:
    symbols = [r for r in _rows() if r["kind"] == "symbol"]
    assert symbols
    for r in symbols:
        for new in _names(r["new"]):
            assert _resolves(new), f"new symbol does not import: {new}"
        for old in _names(r["old"]):
            assert not _resolves(old), f"retired symbol still imports: {old}"


def _section(version: str) -> str | None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.S | re.M)
    return re.sub(r"[\s`'\"]", "", m.group(1)) if m else None


# CHANGELOG.md keeps the newest releases only, so a rename whose release has left the file has its
# `since` pinned here, keyed by the row's first old name. Each value was checked against the notes of
# that release (and, for the provider variable, the tags) before the notes were archived. A row
# whose release is still in the file is checked against the file instead.
_PKG = "decoy_engine"
ARCHIVED_SINCE = {
    f"{_PKG}.{RETIRED_NAME}": "0.16.0",
    f"{_PKG}.run_{RETIRED_NAME}": "0.16.0",
    f"{_PKG}.{RETIRED_NAME.title()}Profile": "0.16.0",
    f"{_PKG}.run_{RETIRED_NAME}_post_mask": "0.16.0",
    f"{_PKG}.{RETIRED_NAME.title()}PostMaskReport": "0.16.0",
    f"run_{RETIRED_NAME}: true": "0.17.0",
    f'quality_metrics["{RETIRED_NAME}_postmask"]': "0.17.0",
    f"{RETIRED_NAME}-post-mask/v1": "0.17.0",
    f"{RETIRED_NAME}.scan": "0.17.0",
    f"route/run_{RETIRED_NAME}_requested": "0.17.0",
    f"route/run_{RETIRED_NAME}": "0.17.0",
    "CUSTOM_PROVIDERS_DIR": "0.24.0",
}


def test_archived_rows_keep_their_verified_release() -> None:
    by_first = {_names(r["old"])[0]: r for r in _rows()}
    for first, since in ARCHIVED_SINCE.items():
        assert first in by_first, f"archived row is gone from the table: {first}"
        assert by_first[first]["since"] == since, f"{first} first shipped in {since}"


def test_since_matches_the_changelog_section() -> None:
    # A row that points at the wrong release fails: the section for `since` must name the old or the
    # new name. A reason code may appear without its namespace. A row of an archived release is held
    # by ARCHIVED_SINCE; a new row has to find its release in the file.
    for r in _rows():
        if _names(r["old"])[0] in ARCHIVED_SINCE:
            continue
        section = _section(r["since"])
        assert section is not None, (
            f"{r['old']}: release {r['since']} is not in CHANGELOG.md; add the row to ARCHIVED_SINCE"
            " only after checking its release"
        )
        names = _names(r["old"]) + _names(r["new"])
        if r["kind"] == "reason code":
            names += [n.rsplit("/", 1)[-1] for n in names]
        if r["kind"] == "symbol":
            names += [n.rsplit(".", 1)[-1] for n in names]
        assert any(re.sub(r"[\s`'\"]", "", n) in section for n in names), (
            f"CHANGELOG {r['since']} names neither side of: {r['old']}"
        )
