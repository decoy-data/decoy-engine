"""MK-E1: the ratchet follows a pure move of a site, and never lets a move hide growth.

Each case builds a scratch git repo, commits a base, edits the working tree and runs the real
``scripts/dev/ratchet_check.py``. Sentry ids are real ones (the identity table is keyed by id);
keys, files and defs are synthetic except in the replay of historical commits (A11).

Rules consulted: universal, risk-and-exceptions, development-loop, testing, proportionality.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tests.sentry import _ratchet
from tests.sentry.layout import _moves as mv
from tests.sentry.layout._ratchet_cases import MOVE_CASES
from tests.sentry.ratchet import _identity as ident
from tests.sentry.ratchet.test_base_run import (
    CHECKER,
    MOVES,
    _checker_files,
    _head_only,
    _install_checker,
    _red,
    _run_base,
)
from tests.sentry.test_ratchet_check import (
    DECISION,
    REASON,
    REG,
    ROOT,
    A,
    _baseline,
    _git,
    _registry,
    _run,
    _write,
)

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

BL = "tests/sentry/baselines/mv.json"


def _dotted(*parts: str) -> str:
    # Joined at run time so the string-target sentry does not read the fixture as a real target.
    return ".".join(("decoy_engine", *parts))


F = "def f(x):\n    return x + 1\n"
CHOKE, CHOKE_ROOT = "canonical-json-choke-point", "src/decoy_engine/"


def _put(repo: Path, sid: str, entries: dict[str, dict[str, object]]) -> None:
    _write(repo, REG, _registry({"a": A, sid: BL}))
    body = {k: {"reason": REASON, **v} for k, v in entries.items()}
    _write(repo, BL, json.dumps({"sentry_id": sid, "created_in": "S0", "entries": body}))


def _files(repo: Path, root: str, files: dict[str, str | None]) -> None:
    for rel, text in files.items():
        if text is None:
            (repo / root / rel).unlink(missing_ok=True)
        else:
            _write(repo, root + rel, text)


def _seed(
    repo: Path, sid: str, root: str, files: dict[str, str], entries: dict[str, dict[str, object]]
) -> None:
    """Commit the base: source files and one baseline."""
    _files(repo, root, dict(files))
    _put(repo, sid, entries)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")


def _out(res: subprocess.CompletedProcess[str]) -> str:
    return res.stdout + res.stderr


def _moved_lines(res: subprocess.CompletedProcess[str]) -> list[str]:
    return [line for line in res.stdout.splitlines() if ": moved " in line]


# --- A1-A6, A9-A10, A15, A20, A21: the shared cases --------------------------------------------


@pytest.mark.parametrize("case", MOVE_CASES, ids=[c[0] for c in MOVE_CASES])
def test_a_shared_move_case(repo: Path, case: tuple) -> None:  # type: ignore[type-arg]
    _name, base, head, old, new, base_extra, head_extra, moved = case
    sid, old_key, new_key = "metadata-carrier-allow", "::".join(old), "::".join(new)
    _seed(repo, sid, "src/", base, {old_key: base_extra})
    _files(repo, "src/", head)
    _put(repo, sid, {new_key: head_extra})
    res = _run(repo)
    if moved:
        assert res.returncode == 0, _out(res)
        want = f"ratchet: {sid}: moved {old_key} -> {new_key} (inferred; same def, old site gone)"
        assert _moved_lines(res) == [want]
    else:
        assert res.returncode == 1, _out(res)
        assert new_key in _out(res) and not _moved_lines(res)


def test_a_tie_of_two_lost_keys_is_a_finding_naming_both(repo: Path) -> None:
    base = {"p/o1.py": F, "p/o2.py": F}
    _seed(repo, CHOKE, CHOKE_ROOT, base, {"p/o1.py::f": {}, "p/o2.py::f": {}})
    _files(repo, CHOKE_ROOT, {"p/o1.py": None, "p/o2.py": None, "p/new.py": F})
    _put(repo, CHOKE, {"p/new.py::f": {}})
    res = _run(repo)
    assert res.returncode == 1, _out(res)
    assert "ambiguous between p/o1.py::f, p/o2.py::f" in _out(res)
    assert not _moved_lines(res)


def test_a_different_bound_name_is_not_a_move(repo: Path) -> None:
    sid, root = "locator-waivers", "src/decoy_engine/"
    _seed(repo, sid, root, {"p/old.py": F}, {"p/old.py::f::path": {}})
    _files(repo, root, {"p/old.py": None, "p/new.py": F})
    _put(repo, sid, {"p/new.py::f::url": {}})
    _red(_run(repo), "p/new.py::f::url")
    _put(repo, sid, {"p/new.py::f::path": {}})
    assert _run(repo).returncode == 0


def test_a_second_unrelated_key_stays_a_finding_beside_an_accepted_move(repo: Path) -> None:
    _seed(repo, CHOKE, CHOKE_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _files(
        repo,
        CHOKE_ROOT,
        {"p/old.py": None, "p/new.py": F, "p/extra.py": F.replace("def f", "def h")},
    )
    _put(repo, CHOKE, {"p/new.py::f": {}, "p/extra.py::h": {}})
    res = _run(repo)
    assert res.returncode == 1, _out(res)
    assert len(_moved_lines(res)) == 1
    failing = [line for line in res.stderr.splitlines() if "FAIL" in line]
    assert any("p/extra.py::h" in line for line in failing)
    assert not any("p/new.py::f" in line for line in failing)


def test_a_move_of_a_guard_key_fails(repo: Path) -> None:
    sid = "sentry-limits"
    _seed(repo, sid, "", {}, {"_ratchet.py::MIN_REASON": {"max": 5}})
    _put(repo, sid, {"_ratchet.py::OTHER": {"max": 5}})
    assert _run(repo).returncode == 1


def test_a_rekeyed_permitted_site_still_follows_its_own_path(repo: Path) -> None:
    sid = "validation-name-messages"
    old, new = "permitted::c/a.py::K.m::aaaaaaaaaa", "permitted::c/a.py::K.m::bbbbbbbbbb"
    _seed(repo, sid, "", {}, {old: {}})
    _put(repo, sid, {new: {}})
    res = _run(repo)
    assert res.returncode == 0, _out(res)
    assert "re-keyed permitted site" in res.stdout and not _moved_lines(res)


# --- A11: replay of historical commits ----------------------------------------------------------

BL_DIR = "tests/sentry/baselines/"
# (name, commit, sentry id, lost key, grown key, declared, verdict). A pair of None replays the
# commit's own baseline change.
REPLAY = (
    (
        "775 f29 consumer",
        "7db7ba243",
        "f29-consumer-inventory",
        "generation/pool/_sampler.py::_derive_pool_indices::exc.code",
        "generation/pool/_sampler.py::derive_pool_indices::exc.code",
        False,
        "moved",
    ),
    (
        "PCR S0 oracle step",
        "12c7bd2a8",
        "lossless-int-columns",
        "adapter_fk_safe_columns::execution/_chunked_oracle.py::_oracle_masked._masked",
        "adapter_fk_safe_columns::execution/chunked/_oracle_step.py::oracle_chunk_step",
        False,
        "growth",
    ),
    (
        "792 is_memory_failure, no declaration",
        "fd27afe3d",
        "engine-exception-text-copies",
        "audit::execution/_isolated_common.py::is_memory_failure::str(exc)::assign",
        "audit::fileaccess/_errors.py::is_memory_failure::str(exc)::assign",
        False,
        "growth",
    ),
    (
        "792 is_memory_failure, declared",
        "fd27afe3d",
        "engine-exception-text-copies",
        "audit::execution/_isolated_common.py::is_memory_failure::str(exc)::assign",
        "audit::fileaccess/_errors.py::is_memory_failure::str(exc)::assign",
        True,
        "moved",
    ),
    (
        "AE5 yaml mark",
        "f43ece79e",
        "engine-exception-text-copies",
        "extra::safe_output/_validation.py::yaml_error_text::getattr(exc.context_mark)::assign",
        "extra::_config_text/_read.py::_yaml_mark::getattr(exc.context_mark)::return",
        True,
        "growth",
    ),
    (
        "vault parquet writer",
        "152de2207",
        "parquet-intermediate-writers",
        "decoy_engine/vault/_writer.py::VaultWriter.serialize",
        "decoy_engine/vault/_format.py::_encode_rows",
        True,
        "growth",
    ),
    (
        "arrow profiler observed_shape",
        "34e52ddee",
        "column-shape-classifier",
        "observed_shape::execution/_chunked_profile.py",
        "observed_shape::profile/arrow/_walk_arrow.py",
        False,
        "growth",
    ),
    ("E5 classify_column", "8414da35c", "column-shape-classifier", None, None, False, "growth"),
    ("F33 signing input", "ad36687a6", "secret-material-census", None, None, False, "growth"),
    ("Arrow facade", "7822182c5", "public-import-boundary", None, None, False, "growth"),
    ("F26 stages", "bbb5c8337", "gcs-call-kwargs", None, None, False, "growth"),
    ("policy to I/O edges", "713c047db", "import-layers", None, None, False, "growth"),
)


def _show(ref: str, path: str) -> str | None:
    res = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "-C", str(ROOT), "show", f"{ref}:{path}"],  # noqa: S607
        capture_output=True,
        text=True,
    )
    return res.stdout if res.returncode == 0 else None


@pytest.mark.parametrize("case", REPLAY, ids=[c[0] for c in REPLAY])
def test_replay_of_a_historical_commit(repo: Path, case: tuple) -> None:  # type: ignore[type-arg]
    _name, commit, sid, old, new, declared, verdict = case
    base_text = _show(f"{commit}^", f"{BL_DIR}{sid}.json")
    head_text = _show(commit, f"{BL_DIR}{sid}.json")
    if base_text is None or head_text is None:
        pytest.skip("the commit is not in this clone's history")
    base_doc, head_doc = json.loads(base_text), json.loads(head_text)
    if old is not None:
        entry = base_doc["entries"][old]
        head_doc = copy.deepcopy(base_doc)
        del head_doc["entries"][old]
        head_doc["entries"][new] = dict(entry) | ({"moved_from": old} if declared else {})
    lost = set(base_doc["entries"]) - set(head_doc["entries"])
    grown = set(head_doc["entries"]) - set(base_doc["entries"])
    shape = ident.IDENTITY.get(sid)
    for key in lost | grown:
        parsed = mv.parse_key(key, shape) if shape else None
        if parsed is None or parsed.dotted:
            continue
        path = shape.root + parsed.file  # type: ignore[union-attr]
        for ref, side in ((f"{commit}^", "base"), (commit, "head")):
            text = _show(ref, path)
            if side == "base" and text is not None:
                _write(repo, path, text)
    _write(repo, REG, _registry({"a": A, sid: BL}))
    _write(repo, BL, json.dumps(base_doc))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "parent")
    for key in lost | grown:
        parsed = mv.parse_key(key, shape) if shape else None
        if parsed is None or parsed.dotted:
            continue
        path = shape.root + parsed.file  # type: ignore[union-attr]
        text = _show(commit, path)
        if text is None:
            (repo / path).unlink(missing_ok=True)
        else:
            _write(repo, path, text)
    _write(repo, BL, json.dumps(head_doc))
    res = _run(repo)
    if verdict == "moved":
        assert res.returncode == 0, _out(res)
        assert _moved_lines(res)
    else:
        assert res.returncode == 1, _out(res)
        assert old is None or not _moved_lines(res)


# --- A12-A13: the identity table ----------------------------------------------------------------


def _registry_ids() -> set[str]:
    doc = tomllib.loads((ROOT / "scripts/dev/sentry_registry.toml").read_text(encoding="utf-8"))
    return {row["id"] for row in doc["sentry"]}


def test_the_identity_table_covers_the_registry_exactly() -> None:
    classified = set(ident.IDENTITY) | set(ident.NO_INFERENCE)
    assert not set(ident.IDENTITY) & set(ident.NO_INFERENCE)
    assert _registry_ids() - classified == set(), "a registry id has no identity row"
    assert classified - _registry_ids() == set(), "an identity row names no registry id"
    assert all(len(reason) >= 10 for reason in ident.NO_INFERENCE.values())
    assert set(ident.NO_INFERENCE) >= _ratchet.GUARD_KEYS | _ratchet.REKEY_PER_SITE


def test_every_shaped_baseline_has_keys_that_parse() -> None:
    for sid, shape in ident.IDENTITY.items():
        path = ROOT / BL_DIR / f"{sid}.json"
        keys = list(json.loads(path.read_text(encoding="utf-8"))["entries"])
        if keys and not any(mv.parse_key(k, shape) for k in keys):
            pytest.fail(f"no key of {sid} parses under its shape")


@pytest.mark.parametrize(
    "fields, key",
    [
        ("FQ", "no-delimiter"),
        ("FQ", "p/old.py::<lambda>"),
        ("FQ", "p/old.py::1x"),
        ("FQ", "p/old.py::f::extra"),
        ("FQ", "../x.py::f"),
        ("FQ", "p/old.txt::f"),
        ("FQ", "/abs/old.py::f"),
        ("FQ", "p/old.py::"),
        ("PFQBB", "other::p/old.py::f::a::b"),
        ("D", "nodots"),
        ("D", "a.b::c.f"),
        ("N", "None"),
    ],
)
def test_a_malformed_key_is_not_a_move_and_never_raises(fields: str, key: str) -> None:
    shape = ident.Identity(fields, "src/", frozenset({"entry"}))
    assert mv.parse_key(key, shape) is None


def test_a_malformed_grown_key_gives_a_finding_not_a_crash(repo: Path) -> None:
    _seed(repo, CHOKE, CHOKE_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _put(repo, CHOKE, {"p/new.py::<lambda>": {}, "weird": {}})
    res = _run(repo)
    assert res.returncode == 1 and "Traceback" not in _out(res)


# --- A14, A18, A20: declared moves ---------------------------------------------------------------

CENSUS = "secret-material-census"
C_OLD, C_NEW = "p/old.py::f::seed", "p/new.py::g::seed"
WITH_F = "def f(seed):\n    return seed\n"
WITH_G = "def g(seed):\n    return seed\n"


def _census_move(repo: Path, base_max: int | None, head_max: int | None) -> None:
    extra = {} if base_max is None else {"max": base_max}
    _seed(repo, CENSUS, "src/", {"p/old.py": WITH_F, "p/new.py": "X = 1\n"}, {C_OLD: extra})
    _files(repo, "src/", {"p/old.py": "X = 1\n", "p/new.py": WITH_G})
    head = {"moved_from": C_OLD} | ({} if head_max is None else {"max": head_max})
    _put(repo, CENSUS, {C_NEW: head})


@pytest.mark.parametrize(
    "base_max, head_max, ok",
    [(None, None, True), (3, 3, True), (3, 2, True), (3, 4, False), (3, None, False)],
)
def test_a_declared_rehome_of_a_counted_entry_may_not_raise_its_max(
    repo: Path, base_max: int | None, head_max: int | None, ok: bool
) -> None:
    _census_move(repo, base_max, head_max)
    res = _run(repo)
    assert (res.returncode == 0) is ok, _out(res)
    if ok:
        assert f"{CENSUS}: moved {C_OLD} -> {C_NEW} (declared; old site gone)" in res.stdout


def test_a_declared_move_on_a_sentry_without_binding_proof_needs_the_old_def_gone(
    repo: Path,
) -> None:
    sid, root = "lossless-int-columns", "src/decoy_engine/"
    old, new = "adapter_fk_safe_columns::p/old.py::f", "adapter_fk_safe_columns::p/new.py::g"
    changed = "def g(x):\n    return x * 2\n"
    _seed(repo, sid, root, {"p/old.py": F}, {old: {}})
    _files(repo, root, {"p/old.py": None, "p/new.py": changed})
    _put(repo, sid, {new: {"moved_from": old}})
    res = _run(repo)
    assert res.returncode == 0, _out(res)
    assert f"moved {old} -> {new} (declared; old site gone)" in res.stdout
    _files(repo, root, {"p/old.py": F})  # the old def survives: it is a copy, not a move
    _red(_run(repo), new)


def test_a_declared_move_on_a_guard_fails(repo: Path) -> None:
    sid = "sentry-limits"
    _seed(repo, sid, "", {}, {"_ratchet.py::MIN_REASON": {"max": 5}})
    _put(repo, sid, {"_ratchet.py::OTHER": {"max": 5, "moved_from": "_ratchet.py::MIN_REASON"}})
    assert _run(repo).returncode == 1


# --- A16: file-level keys follow git's rename record only ---------------------------------------

EVAL = "eval-sites"
BODY = "".join(f"line_{i} = {i}\n" for i in range(12))


def test_an_unrelated_new_file_does_not_pay_for_a_deleted_one(repo: Path) -> None:
    root = "src/decoy_engine/"
    _seed(repo, EVAL, root, {"p/a.py": BODY}, {"p/a.py": {}})
    _files(repo, root, {"p/a.py": None, "p/b.py": "other = 1\n"})
    _put(repo, EVAL, {"p/b.py": {}})
    _git(repo, "add", "-A")
    _red(_run(repo), "p/b.py")


def test_a_git_rename_moves_a_file_level_key(repo: Path) -> None:
    root = "src/decoy_engine/"
    _seed(repo, EVAL, root, {"p/a.py": BODY}, {"p/a.py": {}})
    _git(repo, "mv", f"{root}p/a.py", f"{root}p/b.py")
    _put(repo, EVAL, {"p/b.py": {}})
    res = _run(repo)
    assert res.returncode == 0, _out(res)
    assert f"{EVAL}: moved p/a.py -> p/b.py (inferred; git rename)" in res.stdout


def test_a_rename_with_an_edit_does_not_carry_the_exemption(repo: Path) -> None:
    """Similarity alone must not admit a file-wide exemption: a new bare compile() would ride it."""
    root = "src/decoy_engine/"
    _seed(repo, EVAL, root, {"p/a.py": BODY}, {"p/a.py": {}})
    _git(repo, "mv", f"{root}p/a.py", f"{root}p/b.py")
    _write(repo, f"{root}p/b.py", BODY + "code = compile(src, 'x', 'exec')\n")  # still similar
    _git(repo, "add", "-A")
    _put(repo, EVAL, {"p/b.py": {}})
    res = _run(repo)
    _red(res, "p/b.py")
    assert not _moved_lines(res)


def test_a_declared_move_still_admits_an_edited_rename(repo: Path) -> None:
    root = "src/decoy_engine/"
    _seed(repo, EVAL, root, {"p/a.py": BODY}, {"p/a.py": {}})
    _git(repo, "mv", f"{root}p/a.py", f"{root}p/b.py")
    _write(repo, f"{root}p/b.py", BODY + "code = compile(src, 'x', 'exec')\n")
    _git(repo, "add", "-A")
    _put(repo, EVAL, {"p/b.py": {"moved_from": "p/a.py"}})
    res = _run(repo)
    assert res.returncode == 0, _out(res)
    assert f"{EVAL}: moved p/a.py -> p/b.py (declared; git rename)" in res.stdout


def test_a_rename_git_has_not_recorded_stays_growth(repo: Path) -> None:
    root = "src/decoy_engine/"
    _seed(repo, EVAL, root, {"p/a.py": BODY}, {"p/a.py": {}})
    (repo / root / "p/a.py").rename(repo / root / "p/b.py")  # untracked destination
    _put(repo, EVAL, {"p/b.py": {}})
    _red(_run(repo), "p/b.py")


def test_a_working_tree_edit_after_a_rename_is_judged_as_is(repo: Path) -> None:
    root = "src/decoy_engine/"
    _seed(repo, EVAL, root, {"p/a.py": BODY}, {"p/a.py": {}})
    _git(repo, "mv", f"{root}p/a.py", f"{root}p/b.py")
    _write(repo, f"{root}p/b.py", "rewritten = 1\n")  # no longer similar enough for git
    _put(repo, EVAL, {"p/b.py": {}})
    _red(_run(repo), "p/b.py")


# --- A19: purity ----------------------------------------------------------------------------------


def test_infer_moves_is_pure() -> None:
    shape = ident.IDENTITY[CHOKE]
    lost = {"p/old.py::f": {"reason": REASON, "max": 2}, "p/gone.py::h": {"reason": REASON}}
    grown = {"p/new.py::f": {"reason": REASON, "max": 1}, "p/other.py::k": {"reason": REASON}}
    before = copy.deepcopy((lost, grown))

    def call(lo: dict, gr: dict) -> tuple:  # type: ignore[type-arg]
        return mv.infer_moves(lo, gr, shape, lambda: {}, lambda po, pn: "stub")

    first = call(copy.deepcopy(lost), copy.deepcopy(grown))
    second = call(copy.deepcopy(lost), copy.deepcopy(grown))
    assert first == second and first[0] == [mv.Move("p/old.py::f", "p/new.py::f", "stub")]
    call(lost, grown)
    assert (lost, grown) == before


# --- A22: absence is proven the same way for every key shape -------------------------------------

CLASS = "class C:\n    pass\n"
ROWS = (
    ("metadata-carrier-allow", "p/old.py::f", "p/new.py::f", "src/p/old.py", "src/p/new.py", F),
    (CHOKE, "p/old.py::f", "p/new.py::f", "src/decoy_engine/p/old.py", "src/decoy_engine/p/new.py", F),
    ("serial-resources", "tests/p/old.py::f", "tests/p/new.py::f", "tests/p/old.py", "tests/p/new.py", F),
    ("locator-waivers", "p/old.py::f::path", "p/new.py::f::path", "src/decoy_engine/p/old.py", "src/decoy_engine/p/new.py", F),
    ("lossless-int-columns", "adapter_fk_safe_columns::p/old.py::f", "adapter_fk_safe_columns::p/new.py::f", "src/decoy_engine/p/old.py", "src/decoy_engine/p/new.py", F),
    ("engine-exception-text-copies", "audit::p/old.py::f::x::y", "audit::p/new.py::f::x::y", "src/decoy_engine/p/old.py", "src/decoy_engine/p/new.py", F),
    ("private-file-sinks", "entry::p/old.py::f::os.open::0", "entry::p/new.py::f::os.open::0", "src/p/old.py", "src/p/new.py", F),
    ("gcs-call-kwargs", "p/old.py::f::open::0", "p/new.py::f::open::0", "src/p/old.py", "src/p/new.py", F),
    ("file-access-entry-seams", _dotted("p", "old", "f"), _dotted("p", "new", "f"), "src/decoy_engine/p/old.py", "src/decoy_engine/p/new.py", F),
    ("exception-hierarchy", "decoy_engine.p.old::C", "decoy_engine.p.new::C", "src/decoy_engine/p/old.py", "src/decoy_engine/p/new.py", CLASS),
    ("exception-hierarchy", "decoy_engine.p.old::C", "decoy_engine.p.new::C", "src/decoy_engine/p/old/__init__.py", "src/decoy_engine/p/new/__init__.py", CLASS),
)  # fmt: skip
SCENARIOS = ("moved", "old def survives", "ghost base", "ambiguous new def", "unreadable old path")


def _row_case(repo: Path, row: tuple, scenario: str) -> subprocess.CompletedProcess[str]:  # type: ignore[type-arg]
    sid, old, new, old_path, new_path, text = row
    base = {} if scenario == "ghost base" else {old_path: text}
    _seed(repo, sid, "", base, {old: {}})
    head: dict[str, str | None] = {old_path: None, new_path: text}
    if scenario == "old def survives":
        head[old_path] = text
    if scenario == "ambiguous new def":
        head[new_path] = f"try:\n{_indent(text)}except OSError:\n{_indent(text)}"
    _files(repo, "", head)
    if scenario == "unreadable old path":
        (repo / old_path).symlink_to(repo / new_path)
    _put(repo, sid, {new: {}})
    return _run(repo)


def _indent(text: str) -> str:
    return "".join(f"    {line}\n" for line in text.splitlines())


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("row", ROWS, ids=[f"{r[0]}-{r[3].rsplit('/', 2)[-2]}" for r in ROWS])
def test_old_site_absence_by_key_shape(repo: Path, row: tuple, scenario: str) -> None:  # type: ignore[type-arg]
    res = _row_case(repo, row, scenario)
    if scenario == "moved":
        assert res.returncode == 0, _out(res)
        assert len(_moved_lines(res)) == 1
    else:
        assert res.returncode == 1, _out(res)
        assert not _moved_lines(res)


# --- the one verdict per grown key (the choke point) ----------------------------------------------


def test_every_grown_key_reaches_one_verdict(repo: Path) -> None:
    _seed(repo, CHOKE, CHOKE_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _files(repo, CHOKE_ROOT, {"p/old.py": None, "p/new.py": F})
    _put(repo, CHOKE, {"p/new.py::f": {}, "p/ok.py::k": {}, "p/bad.py::h": {}})
    rows = f'{{ key = "p/ok.py::k", decision = "{DECISION}" }}'
    reg = _registry({"a": A, CHOKE: BL}).replace(
        f'baseline = "{BL}"\n', f'baseline = "{BL}"\napproved_growth = [{rows}]\n'
    )
    _write(repo, REG, reg)
    res = _run(repo)
    assert res.returncode == 1, _out(res)
    assert len(_moved_lines(res)) == 1
    assert "approved growth p/ok.py::k" in res.stdout
    failing = " ".join(line for line in res.stderr.splitlines() if "FAIL" in line)
    assert "p/bad.py::h" in failing and "p/new.py::f" not in failing and "p/ok.py::k" not in failing


# --- A23: the base checker never imports the head's helpers --------------------------------------


@pytest.fixture
def full(repo: Path) -> Path:
    _install_checker(repo)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "checker")
    return repo


def test_a_head_moves_stub_cannot_excuse_an_unrelated_swap(full: Path) -> None:
    other = "def f(x):\n    return x * 2\n"
    _seed(full, CHOKE, CHOKE_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _files(full, CHOKE_ROOT, {"p/old.py": None, "p/new.py": other})
    _put(full, CHOKE, {"p/new.py::f": {}})
    text = (full / MOVES).read_text(encoding="utf-8")
    needle = "proof = proves(olds[old], news[new]) if entry_match(lost[old], grown[new]) else None"
    assert needle in text
    _write(full, MOVES, text.replace(needle, 'proof = "stub"'))
    assert _head_only(full).returncode == 0, "the stub must make the head checker blind"
    _red(_run_base(full), "p/new.py::f")


def test_a_head_identity_table_cannot_classify_a_key_for_the_base(full: Path) -> None:
    sid = "phase-containment"  # no inference in the base table
    _seed(full, sid, CHOKE_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _files(full, CHOKE_ROOT, {"p/old.py": None, "p/new.py": F})
    _put(full, sid, {"p/new.py::f": {}})
    table = full / "tests/sentry/ratchet/_identity.py"
    text = table.read_text(encoding="utf-8")
    needle = '    "wave-b-e0-test-files": Identity("F", ""),\n'
    assert needle in text
    _write(
        full,
        "tests/sentry/ratchet/_identity.py",
        text.replace(needle, needle + f'    "{sid}": Identity("FQ", "{CHOKE_ROOT}"),\n').replace(
            f'    "{sid}": "a bare name with no location part",\n', ""
        ),
    )
    assert _head_only(full).returncode == 0, "the table edit must make the head checker admit it"
    _red(_run_base(full), "p/new.py::f")


def test_the_checker_copy_set_includes_the_move_helpers() -> None:
    copied = _checker_files()
    assert MOVES in copied and "tests/sentry/ratchet/_identity.py" in copied
    text = (ROOT / CHECKER).read_text(encoding="utf-8")
    assert 'LAYOUT_HELPERS = "tests/sentry/layout"' in text


# --- P1: a passing check never raises the head total ---------------------------------------------

POOL = [(f, n) for f in ("p/a.py", "p/b.py") for n in ("f", "g")]
KEYS = [f"{f}::{n}" for f, n in POOL]


def _defs(present: set[tuple[str, str]], file: str) -> str | None:
    names = [n for f, n in POOL if f == file and (f, n) in present]
    return "".join(f"def {n}(x):\n    return x + 1\n" for n in names) or None


def _total(entries: dict[str, dict[str, object]]) -> int:
    return sum(e.get("max", 1) for e in entries.values())  # type: ignore[misc]


@settings(
    derandomize=True,
    max_examples=40,
    deadline=None,
    suppress_health_check=list(HealthCheck),
)
@given(
    base=st.dictionaries(st.sampled_from(KEYS), st.integers(1, 3)),
    head=st.dictionaries(st.sampled_from(KEYS), st.one_of(st.none(), st.integers(1, 3))),
    present=st.sets(st.sampled_from(POOL)),
)
def test_a_passing_check_never_raises_the_head_total(
    base: dict[str, int], head: dict[str, int | None], present: set[tuple[str, str]]
) -> None:
    def entries(side: dict[str, int | None]) -> dict[str, dict[str, object]]:
        return {k: ({} if v is None else {"max": v}) for k, v in side.items()}

    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        _git(repo, "init", "-q", "-b", "main")
        _write(repo, A, _baseline("a", ["m::f"]))
        everything = {f: _defs(set(POOL), f) or "" for f, _ in POOL}
        _seed(repo, CHOKE, CHOKE_ROOT, everything, entries(base))
        for file in {f for f, _ in POOL}:
            text = _defs(present, file)
            _files(repo, CHOKE_ROOT, {file: text})
        _put(repo, CHOKE, entries(head))
        findings, _ = _ratchet.check(repo, "HEAD")
        if findings:
            return
        assert _total(entries(head)) <= _total(entries(base))


# --- an unreadable rename list is reported as such, never as generic bad input -------------------


def _git_launch_fails(monkeypatch: pytest.MonkeyPatch, only: str | None) -> None:
    real = subprocess.run

    def run(argv: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        if only is None or only in argv:
            raise OSError("cannot launch git")
        return real(argv, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(subprocess, "run", run)


def test_a_git_launch_failure_is_a_base_read_error(monkeypatch: pytest.MonkeyPatch) -> None:
    helper = _ratchet._integrity()
    _git_launch_fails(monkeypatch, None)
    with pytest.raises(helper.BaseReadError) as caught:
        helper._git(Path("."), "the rename list", "status")
    assert (caught.value.what, caught.value.side) == ("the rename list", "base")


def test_an_unreadable_rename_list_is_named_in_the_finding(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = "src/decoy_engine/"
    _seed(repo, EVAL, root, {"p/a.py": BODY}, {"p/a.py": {}})
    _git(repo, "mv", f"{root}p/a.py", f"{root}p/b.py")
    _put(repo, EVAL, {"p/b.py": {}})
    _git_launch_fails(monkeypatch, "-M")
    findings, _ = _ratchet.check(repo, "HEAD")
    assert findings == ["cannot read the rename list from the head commit"]
