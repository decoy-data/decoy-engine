"""Fail when a registered sentry baseline grows, is re-homed, or carries a weak reason.

Usage: ratchet_check.py [--root DIR] [--base REF] [--with-base] [--schema-waiver-env]
  --base   default: merge-base of origin/main and HEAD
  --with-base  after the head check, run the checker copied from the base commit (git archive)
           against this tree, so an edit to the checker cannot excuse its own change
A key may not be added, except a key the registry lists under that baseline's `approved_growth`
(an exact key plus a dated `owner YYYY-MM-DD ...` decision; stale or malformed rows fail), and that for sentries in REKEY_PER_SITE the
`permitted::<file>::<site>::<digest>` keys count per site: re-keying a site (same count, new
digest) passes and prints a review line; a higher count or a new site fails.
A key that only moved is not growth: one lost and one grown key of the same sentry with the same
bound, one location part kept, matching entries (max may fall), equal defs and the old site gone
(`tests/sentry/layout/_moves.py`; file-level keys need git's rename record). A new entry may also
declare `moved_from: <old key>`. Each admission prints `<id>: moved <old> -> <new> (...)`; a tie
is a finding.
The logic lives in tests/sentry/_ratchet.py so the unit tests and this gate step share it.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


def _load():
    # Loaded by path: the baseline tree being checked may be a scratch repo without the helper.
    path = Path(__file__).resolve().parents[2] / "tests" / "sentry" / "_ratchet.py"
    spec = importlib.util.spec_from_file_location("_ratchet", path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_ratchet"] = mod
    spec.loader.exec_module(mod)
    return mod


CHECKER = "scripts/dev/ratchet_check.py"
REGISTRY = "scripts/dev/sentry_registry.toml"
BASELINES = "tests/sentry/baselines"
HELPERS = "tests/sentry/ratchet"
LAYOUT_HELPERS = "tests/sentry/layout"
RATCHET = "tests/sentry/_ratchet.py"
EXTRACT = ("scripts/dev", "tests/sentry")
WAIVER_ENV = "RATCHET_SCHEMA_WAIVER"


class _BaseRunError(Exception):
    """A base-run step failed; the message is printed as one FAIL line."""


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "-C", str(root), *args],  # noqa: S607
        capture_output=True,
    )


def _resolve(root: Path, ref: str) -> str | None:
    res = _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return res.stdout.decode().strip() or None if res.returncode == 0 else None


def _base_has_checker(root: Path, sha: str) -> bool:
    """True when the listing holds a regular checker blob, False when it proves absence.

    The head helper is not used here: a tampered helper must not decide whether the base runs.
    """
    res = _git(root, "ls-tree", "-z", sha, "--", CHECKER)
    if res.returncode != 0:
        raise _BaseRunError("cannot list the base tree")
    if not res.stdout:
        return False
    meta = res.stdout.split(b"\t", 1)[0].split(b" ")
    if meta[0] not in (b"100644", b"100755") or meta[1] != b"blob":
        raise _BaseRunError("the base checker is not a regular file")
    return True


def _blobs(root: Path, sha: str, prefix: str) -> dict[str, str]:
    res = _git(root, "ls-tree", "-r", "-z", sha, "--", prefix)
    if res.returncode != 0:
        raise _BaseRunError("cannot list the base tree")
    out: dict[str, str] = {}
    for entry in filter(None, res.stdout.split(b"\0")):
        meta, _, path = entry.partition(b"\t")
        out[path.decode("utf-8", "surrogateescape")] = meta.split(b" ")[2].decode()
    return out


def _head_blobs(root: Path, prefix: str) -> dict[str, str]:
    top = root / prefix
    found = [top] if top.is_file() else [p for p in top.rglob("*") if p.is_file()]
    names = sorted(p.relative_to(root).as_posix() for p in found)
    if not names:
        return {}
    res = _git(root, "hash-object", "--", *names)
    if res.returncode != 0:
        raise _BaseRunError("cannot read the head tree")
    return dict(zip(names, res.stdout.decode().split(), strict=True))


def _differs(root: Path, sha: str, prefix: str, keep: Callable[[str], bool]) -> bool:
    base = {k: v for k, v in _blobs(root, sha, prefix).items() if keep(k)}
    head = {k: v for k, v in _head_blobs(root, prefix).items() if keep(k)}
    return base != head


def _registry_doc(text: bytes) -> dict[str, Any]:
    return tomllib.loads(text.decode("utf-8"))


def _waivers(root: Path, sha: str) -> list[list[str]]:
    """Exact ``[id, field]`` pairs the extracted base checker may waive, or raise ``_BaseRunError``.

    Only a fresh ``[checker_change]`` row that names a field added to existing rows counts. The
    base checker still validates the row itself.
    """
    try:
        head = _registry_doc((root / REGISTRY).read_bytes())
        shown = _git(root, "show", f"{sha}:{REGISTRY}")
        base = _registry_doc(shown.stdout) if shown.returncode == 0 else {}
    except (OSError, ValueError):
        return []  # the base checker reports an unreadable registry
    old, new = base.get("checker_change"), head.get("checker_change")
    fresh = set(new if isinstance(new, dict) else {}) - set(old if isinstance(old, dict) else {})
    if not fresh:
        return []
    if _differs(root, sha, BASELINES, lambda _p: True):
        raise _BaseRunError("checker_change waiver refused: a baseline changed")
    base_rows = {r["id"]: r for r in base.get("sentry", []) if isinstance(r, dict) and "id" in r}
    head_rows = {r["id"]: r for r in head.get("sentry", []) if isinstance(r, dict) and "id" in r}
    pairs = [
        [sid, field]
        for sid, row in sorted(head_rows.items())
        for field in sorted(fresh & set(row))
        if sid in base_rows and field not in base_rows[sid]
    ]
    if not pairs:
        return []
    refusal = "checker_change waiver refused: "
    if set(base_rows) != set(head_rows):
        raise _BaseRunError(refusal + "the registry ids changed")
    added = {tuple(p) for p in pairs}
    for sid, row in head_rows.items():
        if {k: v for k, v in row.items() if (sid, k) not in added} != base_rows[sid]:
            raise _BaseRunError(refusal + f"{sid} has another row edit")

    def loaded(path: str) -> bool:  # the checker, its helper and the helpers it loads, not tests
        return not path.rsplit("/", 1)[1].startswith("test_")

    if not any(_differs(root, sha, d, loaded) for d in (CHECKER, RATCHET, HELPERS, LAYOUT_HELPERS)):
        raise _BaseRunError(refusal + "no checker edit in the diff")
    return pairs


def _extract(root: Path, sha: str, dest: Path) -> None:
    res = _git(root, "archive", "--format=tar", sha, *EXTRACT)
    if res.returncode != 0:
        raise _BaseRunError("cannot extract the base checker")
    try:
        with tarfile.open(fileobj=io.BytesIO(res.stdout)) as tar:
            tar.extractall(dest, filter="data")
    except (tarfile.TarError, OSError, TypeError, ValueError):
        raise _BaseRunError("cannot extract the base checker") from None
    if not (dest / CHECKER).is_file():
        raise _BaseRunError("cannot extract the base checker")


def _run_base(root: Path, sha: str, waivers: list[list[str]]) -> None:
    env = {k: v for k, v in os.environ.items() if k != WAIVER_ENV}
    flags = []
    if waivers:
        env[WAIVER_ENV] = json.dumps(waivers)
        flags = ["--schema-waiver-env"]
    with tempfile.TemporaryDirectory(prefix="ratchet-base-") as tmp:
        _extract(root, sha, Path(tmp))
        try:
            res = subprocess.run(  # noqa: S603 - fixed argv, no shell
                [
                    sys.executable,
                    str(Path(tmp) / CHECKER),
                    "--root",
                    str(root),
                    "--base",
                    sha,
                    *flags,
                ],
                capture_output=True,
                text=True,
                env=env,
            )
        except OSError:
            raise _BaseRunError("base checker failed: it could not be started") from None
    if res.returncode != 0:
        sys.stdout.write(res.stdout)
        sys.stderr.write(res.stderr)
        raise _BaseRunError(f"base checker failed with exit {res.returncode}")
    for line in res.stdout.splitlines():
        if "waived by checker_change" in line:
            print(line)
    print(f"ratchet: base run passed (base {sha[:12]})")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    ap.add_argument("--base")
    ap.add_argument(
        "--schema-waiver-env",
        action="store_true",
        help="read RATCHET_SCHEMA_WAIVER (the extracted base checker only; the head run omits it)",
    )
    ap.add_argument(
        "--with-base",
        action="store_true",
        help="also run the checker extracted from the base commit against this tree",
    )
    args = ap.parse_args(argv)
    if args.with_base and args.schema_waiver_env:
        ap.error("--with-base and --schema-waiver-env cannot be combined")
    base = args.base
    if not base:
        res = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "-C", str(args.root), "merge-base", "origin/main", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            print("ratchet: no merge base; run: git fetch origin main", file=sys.stderr)
            return 2
        base = res.stdout.strip()
    sha = base
    has_base = False
    if args.with_base:
        sha = _resolve(args.root, base) or ""
        if not sha:
            print(f"ratchet: FAIL base commit not found: {base}", file=sys.stderr)
            return 1
        try:
            has_base = _base_has_checker(args.root, sha)
        except _BaseRunError as exc:
            print(f"ratchet: FAIL {exc}", file=sys.stderr)
            return 1
    findings, report = _load().check(
        args.root,
        sha,
        os.environ.get(WAIVER_ENV) if args.schema_waiver_env else None,
    )
    for line in report:
        print(f"ratchet: {line}")
    for line in findings:
        print(f"ratchet: FAIL {line}", file=sys.stderr)
    if findings or not args.with_base:
        return 1 if findings else 0
    if not has_base:
        print("ratchet: base has no checker, base run skipped")
        return 0
    try:
        _run_base(args.root, sha, _waivers(args.root, sha))
    except _BaseRunError as exc:
        print(f"ratchet: FAIL {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
