"""Read the unreleased CHANGELOG text, wherever it lives.

New text goes into one `changelog.d/<slice-slug>.md` fragment per change and is folded into
CHANGELOG.md at release prep, so a test that checks unreleased wording reads it through here and
sees the `[Unreleased]` section and every fragment.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_README = "README.md"


def unreleased_text(root: Path = ROOT) -> str:
    """The `[Unreleased]` section of CHANGELOG.md plus every fragment, fragments in name order."""
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    start = text.index("## [Unreleased]")
    nxt = re.search(r"^## \[", text[start + 5 :], re.M)
    parts = [text[start : start + 5 + nxt.start()] if nxt else text[start:]]
    folder = root / "changelog.d"
    if folder.is_dir():
        parts += [
            p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.md")) if p.name != _README
        ]
    return "\n".join(parts)


# The file at this release tag holds every release up to and including it. Release tags travel with
# the test nodes' clones; the history tag does not.
HISTORY_TAG = "v0.28.24"


def released_section(version: str, root: Path = ROOT) -> str:
    """The text of one released section, from CHANGELOG.md or, for an older release, the file at `HISTORY_TAG`.

    CHANGELOG.md keeps the newest releases only; the file at `HISTORY_TAG` holds the older ones.
    """
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    found = _find(text, version)
    if found is None:
        shown = subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
            ["git", "-C", str(root), "show", f"{HISTORY_TAG}:CHANGELOG.md"],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
        )
        if shown.returncode != 0:
            raise AssertionError(
                f"CHANGELOG.md has no section for {version} and the tag {HISTORY_TAG} is not in "
                "this checkout; fetch the tag or the full history"
            )
        found = _find(shown.stdout, version)
    assert found is not None, f"no CHANGELOG section for {version} here or at {HISTORY_TAG}"
    return found


def _find(text: str, version: str) -> str | None:
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.S | re.M)
    return m.group(1) if m else None
