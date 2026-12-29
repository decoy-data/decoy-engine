"""CHANGELOG ratchet: a consumer-visible break is in its release's Breaking list.

Two named limits:

1. In a release that has a "### Breaking for consumers" list, every entry outside that list
   that says something now fails, is refused or rejected, or raises must be triaged in
   `TRIAGED` by its opening words, with the reason it is not a separate break (normally: the
   Breaking bullet that already covers it). An untriaged entry fails, and so does a stale key.
2. A release section, once a newer release sits above it, is frozen at the digest in
   `tests/fixtures/changelog_released_sections.json`. A post-release change filed under an old
   heading (0.18.0 shipped three breaks filed under `[0.9.0]` this way) changes the digest; a
   genuine correction to an old entry updates the pin in the same diff, so it is reviewed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from scripts.release.stamp_release import release_sections as _releases
from scripts.release.stamp_release import section_digest as _digest

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG = ROOT / "CHANGELOG.md"
PINS = ROOT / "tests" / "fixtures" / "changelog_released_sections.json"

_SUBSECTION = re.compile(r"^### (.+)$", re.M)
_BREAKING = "Breaking for consumers"
_BREAK_WORDS = re.compile(r"now fails?|\brefus(?:e|es|ed)\b|\braises?\b|\brejected\b", re.I)
_KEY_CHARS = 60

# Why an entry outside the Breaking list is no separate break: version -> first 60 normalized
# characters of the entry -> reason. Kept in a fixture so the stamp can drop the rows of a release
# that leaves CHANGELOG.md, in the same write as its pin.
TRIAGE_FILE = ROOT / "tests" / "fixtures" / "changelog_triage.json"
TRIAGED: dict[tuple[str, str], str] = {
    (version, key): reason
    for version, rows in json.loads(TRIAGE_FILE.read_text(encoding="utf-8")).items()
    for key, reason in rows.items()
}


def _entries_outside_breaking(section: str) -> list[str] | None:
    """Normalized entries (bullets and paragraphs) outside the Breaking list, or None when the
    release has no Breaking list."""
    subs = list(_SUBSECTION.finditer(section))
    if not any(s.group(1).startswith(_BREAKING) for s in subs):
        return None
    out: list[str] = []
    for i, sub in enumerate(subs):
        if sub.group(1).startswith(_BREAKING):
            continue
        body = section[sub.end() : subs[i + 1].start() if i + 1 < len(subs) else len(section)]
        for entry in re.split(r"\n(?=- )|\n\s*\n", body):
            normalized = " ".join(entry.split())
            if normalized:
                out.append(normalized)
    return out


def _untriaged_and_stale(text: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    seen: set[tuple[str, str]] = set()
    untriaged: list[tuple[str, str]] = []
    for version, section in _releases(text):
        entries = _entries_outside_breaking(section)
        for entry in entries or []:
            if not _BREAK_WORDS.search(entry):
                continue
            key = (version, entry[:_KEY_CHARS])
            seen.add(key)
            if key not in TRIAGED:
                untriaged.append(key)
    return untriaged, sorted(set(TRIAGED) - seen)


def test_every_break_phrase_outside_the_breaking_list_is_triaged() -> None:
    untriaged, _stale = _untriaged_and_stale(CHANGELOG.read_text(encoding="utf-8"))
    assert not untriaged, (
        "entries that say something now fails, is refused or raises sit outside their release's "
        "Breaking list: add the break to that list, then key the entry in TRIAGED with the reason "
        f"it is covered: {untriaged}"
    )


def test_no_triage_key_is_stale() -> None:
    _untriaged, stale = _untriaged_and_stale(CHANGELOG.read_text(encoding="utf-8"))
    assert not stale, f"TRIAGED keys that match no entry any more; remove them: {stale}"


def test_released_sections_match_their_pins() -> None:
    releases = _releases(CHANGELOG.read_text(encoding="utf-8"))
    actual = {version: _digest(section) for version, section in releases[1:]}
    pinned = json.loads(PINS.read_text(encoding="utf-8"))
    missing = sorted(set(actual) - set(pinned))
    changed = sorted(v for v in actual if v in pinned and pinned[v] != actual[v])
    gone = sorted(set(pinned) - set(actual))
    assert not (missing or changed or gone), (
        "a released CHANGELOG section changed or lost its pin. A change made after a release "
        "belongs in the newest section; a correction to an old entry updates "
        f"{PINS.relative_to(ROOT)} in the same diff. missing={missing} changed={changed} "
        f"gone={gone}"
    )


def test_the_ratchet_catches_a_break_filed_outside_the_list() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    # A patch release may carry no Breaking list; the ratchet only reads releases that do.
    newest = next(v for v, sec in _releases(text) if _entries_outside_breaking(sec) is not None)
    marker = f"## [{newest}]"
    head, tail = text.split(marker, 1)
    planted = "\n### Changed (planted)\n\n- A planted option now fails with `planted_code`.\n"
    first_sub = tail.index("\n### ")
    mutated = head + marker + tail[:first_sub] + planted + tail[first_sub:]
    untriaged, _ = _untriaged_and_stale(mutated)
    assert (newest, "- A planted option now fails with `planted_code`.") in untriaged


def test_the_pins_catch_an_entry_filed_under_an_old_release() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    old_version, old_section = _releases(text)[-1]
    mutated = text.replace(old_section, old_section + "\n- filed late\n", 1)
    actual = {v: _digest(s) for v, s in _releases(mutated)[1:]}
    pinned = json.loads(PINS.read_text(encoding="utf-8"))
    assert actual[old_version] != pinned[old_version]


def test_editing_the_link_footer_moves_no_pin() -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    edited = text.rstrip("\n") + "\n[0.0.1]: https://example.invalid/moved\n"
    before = {v: _digest(s) for v, s in _releases(text)}
    after = {v: _digest(s) for v, s in _releases(edited)}
    assert before == after


def test_a_reference_inside_the_oldest_section_stays_in_its_digest() -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    oldest = _releases(text)[-1][0]
    head, sep, tail = text.partition(f"## [{oldest}]")
    assert sep
    body_end = tail.index("\n\n") + 2
    inner = tail[:body_end] + "[ref]: https://example.invalid/x\n\nmore text\n\n" + tail[body_end:]
    edited = head + sep + inner
    section = dict(_releases(edited))[oldest]
    assert "more text" in section
    assert "[ref]: https://example.invalid/x" in section
