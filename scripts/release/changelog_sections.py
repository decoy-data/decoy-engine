"""The release sections of CHANGELOG.md: reading them, pinning them and trimming old ones.

`stamp_release.py` uses these, and the changelog tests read them through it. CHANGELOG.md keeps the
newest `KEEP_RELEASES` releases.
"""

from __future__ import annotations

import hashlib
import re

KEEP_RELEASES = 10
_RELEASE = re.compile(r"^## \[(\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?)\] - \d{4}-\d{2}-\d{2}$", re.M)
_LINK_DEF = re.compile(r"\[[^\]\n]+\]: https?://\S*")


def _footer_start(text: str) -> int:
    """Offset where the trailing link-reference block starts (len(text) if there is none).

    Only the block at end of file counts, so a reference definition inside a section body
    never cuts that section short.
    """
    end = len(text)
    start = end
    for line in reversed(text.splitlines(keepends=True)):
        stripped = line.strip()
        if stripped and not _LINK_DEF.fullmatch(stripped):
            break
        end -= len(line)
        if stripped:
            start = end
    return start


def release_sections(text: str) -> list[tuple[str, str]]:
    """(version, section text from its heading up to the next release heading), newest first.

    The oldest section stops at the link-reference footer: those links belong to the whole
    file, so editing one (an org move, a new compare link) must not change a released pin.
    """
    marks = list(_RELEASE.finditer(text))
    out = []
    for i, m in enumerate(marks):
        if i + 1 < len(marks):
            end = marks[i + 1].start()
        else:
            end = max(_footer_start(text), m.end())
        out.append((m.group(1), text[m.start() : end]))
    return out


def trim_changelog(text: str, keep: int = KEEP_RELEASES) -> tuple[str, list[str]]:
    """The text with only the newest `keep` release sections, and the versions that were dropped.

    A dropped release stays readable in this file at its own release tag, as the notes stood at
    release time (see the note at the top of CHANGELOG.md); a section corrected after its release
    needs an archive tag first. The link-reference footer stays whole.
    """
    marks = list(_RELEASE.finditer(text))
    if len(marks) <= keep:
        return text, []
    cut = marks[keep].start()
    footer = _footer_start(text)
    dropped = [m.group(1) for m in marks[keep:]]
    return text[:cut] + text[footer:], dropped


def section_digest(section: str) -> str:
    lines = [line.rstrip() for line in section.strip().splitlines()]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
