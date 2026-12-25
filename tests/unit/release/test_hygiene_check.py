"""`scripts/release/hygiene_check.py`: the scanner, the ratchet and the archive mode.

The seven mutations of the plan are run here on in-memory trees against the real rule file
(`ci/hygiene.toml`), so a pattern change that stops a class from firing turns a case red. This
file holds marker text on purpose and is listed in `scan.exempt`. Cases that write a real git
repository check the walk itself.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest
from scripts.release import hygiene_check as hc

REPO = Path(__file__).resolve().parents[3]
RULES = hc.load_rules(REPO)
CLASSES = RULES.classes()


def run(files: dict[str, str | None]) -> list[hc.Finding]:
    return hc.scan(files, files.get, RULES)


def ids(found: list[hc.Finding]) -> set[tuple[str, str]]:
    return {(f.path, f.marker) for f in found}


# --- the seven mutations of the guard -----------------------------------------------------------


def test_clean_tree_has_no_finding() -> None:
    assert run({"docs/a.md": "plain text\n", "src/x.py": "x = 1\n"}) == []


def test_m1_an_agent_instruction_file_at_the_root_is_a_denied_path() -> None:
    found = run({"CLAUDE.md": ""})
    assert [(f.path, f.cls, f.marker) for f in found] == [("CLAUDE.md", "A", "path-deny")]


def test_m2_a_verdict_line_in_a_clean_doc() -> None:
    found = run({"docs/a.md": "ok\nCodex R2 GO\n"})
    assert {(f.line, f.marker, f.cls) for f in found} >= {
        (2, "agent-name", "B"),
        (2, "verdict", "B"),
    }


def test_m3_an_owner_tag_in_a_clean_doc() -> None:
    found = run({"docs/a.md": "kept (owner 2026-12-10)\n"})
    assert [(f.marker, f.cls) for f in found] == [("owner-tag", "C")]


def test_m4_a_gitignore_without_the_claude_row_is_missing_that_row() -> None:
    full = "\n".join(RULES.deny) + "\n"
    assert hc.missing_ignore_rows(full, RULES) == []
    short = "\n".join(r for r in RULES.deny if r != ".claude/") + "\n"
    assert [RULES.deny[f.line - 1] for f in hc.missing_ignore_rows(short, RULES)] == [".claude/"]
    assert len(hc.missing_ignore_rows("", RULES)) == len(RULES.deny)


@pytest.fixture
def make_sdist(tmp_path: Path):
    def build(members: dict[str, str]) -> Path:
        out = tmp_path / "pkg-1.0.tar.gz"
        with tarfile.open(out, "w:gz") as tar:
            for name, body in members.items():
                data = body.encode()
                info = tarfile.TarInfo(f"pkg-1.0/{name}")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        return out

    return build


def test_m5_a_denied_path_inside_an_sdist_is_found_under_the_repo_path(make_sdist) -> None:
    clean = make_sdist({"src/x.py": "x = 1\n"})
    assert hc.scan(hc.archive_names(clean), hc._no_text, RULES) == []
    bad = make_sdist({"src/x.py": "x = 1\n", "docs/handoffs/x.md": "h\n", ".claude/x": "c\n"})
    found = hc.scan(hc.archive_names(bad), hc._no_text, RULES)
    assert ids(found) == {("docs/handoffs/x.md", "path-deny"), (".claude/x", "path-deny")}


def test_archive_mode_reads_a_wheel_without_stripping_a_root(tmp_path: Path) -> None:
    wheel = tmp_path / "pkg-1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("pkg/__init__.py", "")
        z.writestr("AGENTS.md", "x")
    assert ids(hc.scan(hc.archive_names(wheel), hc._no_text, RULES)) == {("AGENTS.md", "path-deny")}
    assert hc.main(["--root", str(REPO), "archive", str(wheel)]) == 1


def _finding(path: str, marker: str, line: int = 1) -> hc.Finding:
    return hc.Finding(path, line, marker, RULES.classes()[marker])


def test_m6_a_baseline_count_with_no_matching_line_is_red() -> None:
    live = [_finding("a.md", "agent-name"), _finding("a.md", "agent-name", 2)]
    assert hc.ratchet_problems(live, {"a.md::agent-name": 2}, CLASSES) == []
    raised = hc.ratchet_problems(live, {"a.md::agent-name": 3}, CLASSES)
    assert "count fell to 2, baseline holds 3" in raised[0]
    assert hc.WRITE_COMMAND in raised[-1]


def test_a_new_owner_tag_prints_the_form_to_write() -> None:
    hit = [hc.Finding("a.md", 1, "owner-tag", "C")]
    assert hc.OLD_FORM_HINT in hc.ratchet_problems(hit, {}, CLASSES)
    assert hc.OLD_FORM_HINT not in hc.ratchet_problems(hit, {"a.md::owner-tag": 1}, CLASSES)
    other = [hc.Finding("a.md", 1, "agent-name", "B")]
    assert hc.OLD_FORM_HINT not in hc.ratchet_problems(other, {}, CLASSES)


def test_a_count_that_rose_and_a_new_file_are_red() -> None:
    live = [_finding("a.md", "agent-name", 4), _finding("b.md", "verdict", 9)]
    out = hc.ratchet_problems(live, {"a.md::agent-name": 0, "c.md::verdict": 1}, CLASSES)
    assert any("a.md: class B agent-name: count rose, 1 found, 0 allowed" in p for p in out)
    assert any("b.md: class B verdict: new hit, 1 found, 0 allowed (lines 9)" in p for p in out)
    assert any("c.md: class B verdict: count fell" in p for p in out)
    assert hc.ratchet_problems(live[:1], {"a.md::agent-name": 0}, CLASSES) != []


def test_m7_a_gitignore_comment_is_scanned_but_the_exact_deny_rows_are_not() -> None:
    assert ids(run({".gitignore": "build/\n# Codex notes\n"})) == {(".gitignore", "agent-name")}
    rows = "\n".join(RULES.deny)
    assert run({".gitignore": f"build/\n{rows}\nCLAUDE.md  \n"}) == []
    assert ids(run({".gitignore": "  CLAUDE.md\n"})) == {(".gitignore", "agent-name")}
    assert ids(run({".gitignore": "CLAUDE.md local copy\n"})) == {(".gitignore", "agent-name")}


# --- known good and known bad lines -------------------------------------------------------------


def test_green_cases_do_not_fire() -> None:
    assert run({"docs/a.md": "an aggregate of rows\n"}) == []
    assert run({"tests/fixtures/people.csv": "Connor Dennis,1\n"}) == []
    assert run({"src/m.py": "# born mode with the owner bits forced\n"}) == []
    assert run({"src/m.py": "# round 3 of the cipher\n"}) == []


def test_red_cases_report_agent_name_in_code_and_in_a_record() -> None:
    golden = run({"tests/integration/golden/example.py": "# Codex wrote this\n"})
    record = run({"docs/records/example.jsonl": '{"note": "Codex"}\n'})
    assert ids(golden) == {("tests/integration/golden/example.py", "agent-name")}
    assert ids(record) == {("docs/records/example.jsonl", "agent-name")}


def test_data_files_are_name_only_outside_docs() -> None:
    assert run({"data/x.csv": "Codex\n"}) == []
    assert run({"data/CLAUDE.md": "x\n"}) != []
    assert ids(run({"docs/x.tsv": "Codex\n"})) == {("docs/x.tsv", "agent-name")}


def test_a_file_that_cannot_be_read_is_checked_by_name_only() -> None:
    assert run({"bin/blob.dat": None}) == []
    assert ids(run({".cursor/blob.dat": None})) == {(".cursor/blob.dat", "path-deny")}


def test_an_exempt_file_is_skipped_whole() -> None:
    assert run({"ci/hygiene.toml": "Codex\n"}) == []


def test_findings_hold_no_file_text() -> None:
    found = run({"docs/a.md": "secret-word Codex R2 GO (owner 2026-12-10) Cam\n"})
    shown = "\n".join(f.render() for f in found)
    assert found and "secret-word" not in shown and "2026" not in shown
    for problem in hc.ratchet_problems(found, {}, CLASSES):
        assert "secret-word" not in problem


@pytest.mark.parametrize(
    ("glob", "yes", "no"),
    [
        (".claude/", [".claude/x", "a/.claude/x/y"], [".claude", "claude/x", "a/x.claude/y"]),
        ("CLAUDE.md", ["CLAUDE.md", "sub/CLAUDE.md"], ["CLAUDE.md.bak", "MYCLAUDE.md"]),
        ("docs/handoffs/", ["docs/handoffs/x.md"], ["a/docs/handoffs/x.md", "docs/handoffs"]),
        ("**/*plangate*", ["plangate.md", "docs/plans/a-plangate.md"], ["docs/plans/a.md"]),
        ("**/*-brief.md", ["x-brief.md", "a/b/x-brief.md"], ["x-brief.mdx", "briefs.md"]),
        (".aider*", [".aider.conf.yml", "a/.aiderignore"], ["aider.md"]),
    ],
)
def test_deny_glob_matching(glob: str, yes: list[str], no: list[str]) -> None:
    rx = hc.glob_regex(glob)
    assert all(rx.fullmatch(p) for p in yes)
    assert not any(rx.fullmatch(p) for p in no)


def test_every_deny_row_of_the_real_rule_file_matches_its_own_name() -> None:
    for row in RULES.deny:
        probe = row.replace("**/", "").replace("*", "x")
        assert hc.is_denied(probe, RULES), row


# --- the rule file ------------------------------------------------------------------------------


def test_digest_ignores_scan_exempt_and_follows_a_pattern_change() -> None:
    text = (REPO / hc.RULES).read_text(encoding="utf-8")
    other_exempt = text.replace('"tests/sentry/baselines/hygiene.json",', '"other/path",')
    assert other_exempt != text
    assert hc.digest(other_exempt) == hc.digest(text)
    assert hc.digest(text.replace("NO-GO", "NO-STOP")) != hc.digest(text)


@pytest.mark.parametrize("bad", ["", "schema = 2\n", "schema = 1\n[paths]\n", 'schema = "x"'])
def test_a_rule_file_that_breaks_schema_one_is_refused(bad: str) -> None:
    with pytest.raises(hc.RulesError):
        hc.parse_rules(bad)


# --- the walk over a real repository -------------------------------------------------------------


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # noqa: S603, S607
    files = {"ci/hygiene.toml": (REPO / hc.RULES).read_text(encoding="utf-8"), **files}
    for name, body in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)  # noqa: S603, S607
    return tmp_path


def test_the_walk_sees_a_tracked_file_under_a_dot_directory(tmp_path: Path) -> None:
    root = _repo(tmp_path, {".cursor/rules/a.txt": "x\n", ".gitignore": "build/\n"})
    found = hc.tree_findings(root, hc.load_rules(root))
    assert ("/".join((".cursor", "rules", "a.txt")), "path-deny") in ids(found)


def test_tree_mode_writes_the_baseline_and_then_holds_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _repo(tmp_path, {"docs/a.md": "Codex\nCodex\n", ".gitignore": "\n".join(RULES.deny)})
    assert hc.main(["--root", str(root), "tree"]) == 2  # no baseline file yet
    assert hc.main(["--root", str(root), "tree", "--write-baseline"]) == 0
    doc = json.loads((root / hc.BASELINE).read_text(encoding="utf-8"))
    assert doc["entries"] == {"docs/a.md::agent-name": {"reason": hc.BASELINE_REASON, "max": 2}}
    assert hc.main(["--root", str(root), "tree"]) == 0
    (root / "docs/a.md").write_text("Codex\n", encoding="utf-8")
    capsys.readouterr()
    assert hc.main(["--root", str(root), "tree"]) == 1
    assert hc.WRITE_COMMAND in capsys.readouterr().out
    assert hc.main(["--root", str(root), "tree", "--write-baseline"]) == 0
    assert hc.main(["--root", str(root), "tree"]) == 0


def test_the_baseline_writer_refuses_to_grow_a_count(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"docs/a.md": "Codex\n", ".gitignore": "\n".join(RULES.deny)})
    assert hc.main(["--root", str(root), "tree", "--write-baseline"]) == 0
    (root / "docs/a.md").write_text("Codex\nCodex\n", encoding="utf-8")
    assert hc.main(["--root", str(root), "tree", "--write-baseline"]) == 1
    doc = json.loads((root / hc.BASELINE).read_text(encoding="utf-8"))
    assert doc["entries"]["docs/a.md::agent-name"]["max"] == 1


def test_gitignore_mode_is_strict(tmp_path: Path) -> None:
    root = _repo(tmp_path, {".gitignore": "build/\n"})
    assert hc.main(["--root", str(root), "gitignore"]) == 1
    (root / ".gitignore").write_text("\n".join(RULES.deny) + "\n", encoding="utf-8")
    assert hc.main(["--root", str(root), "gitignore"]) == 0


def test_file_mode_names_a_path_given_inside_the_root(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"docs/a.md": "Codex\n"})
    assert hc.main(["--root", str(root), "file", str(root / "docs/a.md")]) == 1
    assert hc.main(["--root", str(root), "file", str(root / "ci/hygiene.toml")]) == 0


def test_a_missing_rule_file_is_a_precondition_failure(tmp_path: Path) -> None:
    assert hc.main(["--root", str(tmp_path), "gitignore"]) == 2


# --- review fixes: whitespace, links, spelling, missing inputs, strict counts --------------------


def test_an_indented_ignore_row_does_not_count_and_git_agrees(tmp_path: Path) -> None:
    root = _repo(tmp_path, {".gitignore": "  .claude/\n"})
    rows = [RULES.deny[f.line - 1] for f in hc.missing_ignore_rows("  .claude/\n", RULES)]
    assert ".claude/" in rows
    check = ["git", "-C", str(root), "check-ignore", "-q", ".claude/x"]
    assert subprocess.run(check, check=False).returncode == 1  # noqa: S603
    (root / ".gitignore").write_text(".claude/   \n", encoding="utf-8")
    assert subprocess.run(check, check=False).returncode == 0  # noqa: S603
    assert ".claude/" not in [
        RULES.deny[f.line - 1] for f in hc.missing_ignore_rows(".claude/   \n", RULES)
    ]


def test_a_link_named_like_a_denied_path_is_found_in_an_archive(tmp_path: Path) -> None:
    out = tmp_path / "pkg-1.0.tar.gz"
    with tarfile.open(out, "w:gz") as tar:
        link = tarfile.TarInfo("pkg-1.0/docs/handoffs/x.md")
        link.type, link.linkname = tarfile.SYMTYPE, "/nowhere"
        tar.addfile(link)
    found = hc.scan(hc.archive_names(out), hc._no_text, RULES)
    assert ids(found) == {("docs/handoffs/x.md", "path-deny")}


def test_a_tracked_dangling_link_with_a_denied_name_is_found(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"src/x.py": "x = 1\n", ".gitignore": "build/\n"})
    (root / "docs/handoffs").mkdir(parents=True)
    (root / "docs/handoffs/x.md").symlink_to("/nowhere")
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)  # noqa: S603, S607
    found = hc.tree_findings(root, hc.load_rules(root))
    assert ("docs/handoffs/x.md", "path-deny") in ids(found)


def test_file_mode_normalises_the_spelling_of_a_named_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repo(tmp_path, {"docs/records/a.jsonl": '{"note": "Codex"}\n'})
    monkeypatch.chdir(root)
    for spelling in (
        "docs/records/a.jsonl",
        "./docs/records/a.jsonl",
        "docs/../docs/records/a.jsonl",
    ):
        assert hc.main(["--root", str(root), "file", spelling]) == 1, spelling


def test_file_mode_fails_on_a_missing_or_outside_path(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"docs/a.md": "ok\n"})
    assert hc.main(["--root", str(root), "file", str(root / "docs/none.md")]) == 2
    assert hc.main(["--root", str(root), "file", "/etc/hostname"]) == 2


def test_a_missing_gitignore_or_baseline_is_an_error_not_an_empty_input(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"docs/a.md": "ok\n"})
    assert hc.main(["--root", str(root), "tree"]) == 2  # no .gitignore
    assert hc.main(["--root", str(root), "gitignore"]) == 2
    (root / ".gitignore").write_text("\n".join(RULES.deny) + "\n", encoding="utf-8")
    assert hc.main(["--root", str(root), "tree"]) == 2  # no baseline


@pytest.mark.parametrize("count", ['"3"', "true", "0", "1.5", "-1"])
def test_a_baseline_count_that_is_not_a_positive_integer_is_refused(count: str) -> None:
    text = f'{{"entries": {{"a.md::agent-name": {{"max": {count}}}}}}}'
    with pytest.raises(ValueError):
        hc.load_baseline(text)


def test_an_empty_baseline_cannot_be_grown_by_the_writer(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"docs/a.md": "ok\n", ".gitignore": "\n".join(RULES.deny)})
    assert hc.main(["--root", str(root), "tree", "--write-baseline"]) == 0
    (root / "docs/a.md").write_text("Codex\n", encoding="utf-8")
    assert hc.main(["--root", str(root), "tree", "--write-baseline"]) == 1
    doc = json.loads((root / hc.BASELINE).read_text(encoding="utf-8"))
    assert doc["entries"] == {}


def test_a_path_that_holds_the_key_separator_is_reported_by_its_last_part() -> None:
    odd = "docs/a::b.md"
    out = hc.ratchet_problems([_finding(odd, "verdict", 3)], {}, CLASSES)
    assert out == [f"{odd}: class B verdict: new hit, 1 found, 0 allowed (lines 3)"]
    assert hc.ratchet_problems([], {f"{odd}::verdict": 1}, CLASSES)[0].startswith(f"{odd}: class B")


def test_a_marker_without_a_class_is_refused() -> None:
    text = (REPO / hc.RULES).read_text(encoding="utf-8").replace('class = "B"\n', "", 1)
    with pytest.raises(hc.RulesError):
        hc.parse_rules(text)


def test_the_singular_owner_call_arm_needs_a_word_boundary() -> None:
    clean = "# the route owner calls it\n# the owner calls close() once\n"
    assert run({"src/decoy_engine/a.py": clean}) == []
    both = run({"src/decoy_engine/a.py": clean + "Owner call: ship it\n"})
    assert [(f.line, f.marker) for f in both] == [(3, "owner-addressed")]


def test_lines_split_on_newline_only_and_keep_leading_spaces() -> None:
    assert hc.split_lines("a\x0cb\r\nCodex  \n  x\n") == ["a\x0cb", "Codex", "  x"]
    assert hc.split_lines("a\rb\n") == ["a\rb"]  # a lone CR is part of its line, as in git
    found = run({"docs/a.md": "a\x0cb\nCodex\n"})
    assert [(f.line, f.marker) for f in found] == [(2, "agent-name")]


def test_a_crlf_gitignore_is_read_like_git(tmp_path: Path) -> None:
    root = _repo(tmp_path, {".gitignore": "\r\n".join(RULES.deny) + "\r\n"})
    assert hc.main(["--root", str(root), "gitignore"]) == 0
    assert not [
        f for f in hc.tree_findings(root, hc.load_rules(root)) if f.marker == "gitignore-row"
    ]
    check = ["git", "-C", str(root), "check-ignore", "-q", ".claude/x"]
    assert subprocess.run(check, check=False).returncode == 0  # noqa: S603


def test_a_binary_file_with_a_nul_byte_is_checked_by_name_only(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"data/blob.bin": "Codex\x00tail"})
    assert hc.read_utf8(root)("data/blob.bin") is None
    assert hc.scan(["data/blob.bin"], hc.read_utf8(root), hc.load_rules(root)) == []


def test_a_read_error_on_a_regular_file_is_exit_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repo(tmp_path, {"docs/a.md": "ok\n", ".gitignore": "build/\n"})
    real = Path.read_bytes

    def broken(self: Path) -> bytes:
        if self.name == "a.md":
            raise PermissionError("denied")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", broken)
    monkeypatch.chdir(root)
    assert hc.main(["--root", str(root), "file", "docs/a.md"]) == 2
    assert hc.main(["--root", str(root), "tree"]) == 2


def test_a_named_directory_is_exit_two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _repo(tmp_path, {"docs/a.md": "ok\n"})
    monkeypatch.chdir(root)
    assert hc.main(["--root", str(root), "file", "docs"]) == 2


def test_a_relative_name_resolves_against_root_not_the_working_directory(tmp_path: Path) -> None:
    root = _repo(tmp_path / "repo", {"docs/a.md": "Codex\n"})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    script = REPO / "scripts" / "release" / "hygiene_check.py"
    run_ = subprocess.run(  # noqa: S603
        [sys.executable, str(script), "--root", str(root), "file", "docs/a.md"],
        cwd=elsewhere,
        check=False,
        capture_output=True,
    )
    assert run_.returncode == 1, run_.stderr


def test_the_baseline_reader_is_the_strict_registered_parser(tmp_path: Path) -> None:
    good = '{"sentry_id": "hygiene", "created_in": "X", "entries": {"a.md::verdict": {"reason": "kept for now", "max": 1}}}'
    assert hc.load_baseline(good) == {"a.md::verdict": 1}
    dup = '{"sentry_id": "hygiene", "entries": {"a::verdict": {"reason": "r", "max": 1}, "a::verdict": {"reason": "r", "max": 1}}}'
    for bad in (
        dup,
        '{"entries": {}}',  # no sentry id
        '{"sentry_id": "other", "entries": {}}',
        '{"sentry_id": "hygiene", "entries": {"a::verdict": {"max": 1}}}',  # no reason
    ):
        with pytest.raises(ValueError):
            hc.load_baseline(bad)


def test_a_missing_first_baseline_is_written_but_an_unreadable_one_is_not(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"docs/a.md": "ok\n", ".gitignore": "\n".join(RULES.deny)})
    assert hc.main(["--root", str(root), "tree", "--write-baseline"]) == 0  # first write
    path = root / hc.BASELINE
    path.write_text("{ not json", encoding="utf-8")
    assert hc.main(["--root", str(root), "tree", "--write-baseline"]) == 2
    assert path.read_text(encoding="utf-8") == "{ not json"
    path.unlink()
    path.mkdir()  # exists but cannot be read as a file
    assert hc.main(["--root", str(root), "tree", "--write-baseline"]) == 2


def test_growth_is_decided_from_counts_whatever_the_file_name(tmp_path: Path) -> None:
    root = _repo(tmp_path, {"docs/ok.md": "fine\n", ".gitignore": "\n".join(RULES.deny)})
    assert hc.main(["--root", str(root), "tree", "--write-baseline"]) == 0
    before = (root / hc.BASELINE).read_bytes()
    odd = root / "docs/Why throughput fell from peak.md"
    odd.write_text("Codex\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)  # noqa: S603, S607
    assert hc.main(["--root", str(root), "tree", "--write-baseline"]) == 1
    assert (root / hc.BASELINE).read_bytes() == before
