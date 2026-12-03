"""Sentry test: docs do not restate pandas as the oracle.

The pandas route is not the definition of correct output. The written rule in
docs/strategies.md (Output rules) and fixed vectors decide what is correct, and
byte parity with pandas is only a metric. This check fails when one of the
retired sentences that made pandas parity mandatory comes back into a doc.

Whitespace is collapsed before matching, so a sentence that a line break splits
across two lines still matches. A line-based grep misses that case.

Scope: every *.md under docs/ except plans/, records/ and archive/ (those hold
history and may quote the old wording), plus CODEMAP.md.
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO = Path(__file__).parents[4]
DOCS = REPO / "docs"
EXCLUDED_DIRS = frozenset({"plans", "records", "archive"})

RETIRED_SENTENCES = (
    "byte-parity with the full-frame oracle is mandatory",
    "downgrades to the byte-identical full-frame oracle",
    "reference oracle for every native route",
    "byte-identical to the pandas oracle",
)


def _scanned_files() -> list[Path]:
    files = [
        path
        for path in sorted(DOCS.rglob("*.md"))
        if not EXCLUDED_DIRS.intersection(path.relative_to(DOCS).parts)
    ]
    files.append(REPO / "CODEMAP.md")
    return files


def _collapsed(text: str) -> str:
    return " ".join(text.split()).lower()


def test_scope_covers_the_docs_this_rule_governs() -> None:
    names = {path.relative_to(REPO).as_posix() for path in _scanned_files()}
    assert "docs/execution-backends.md" in names
    assert "docs/strategies.md" in names
    assert "docs/compatibility-contract.md" in names


@pytest.mark.parametrize(
    "doc",
    _scanned_files(),
    ids=lambda path: path.relative_to(REPO).as_posix(),
)
def test_doc_does_not_restate_pandas_as_the_oracle(doc: Path) -> None:
    text = _collapsed(doc.read_text(encoding="utf-8"))
    hits = [sentence for sentence in RETIRED_SENTENCES if sentence in text]
    assert not hits, f"{doc.relative_to(REPO)} restates a retired pandas-oracle sentence: {hits}"
