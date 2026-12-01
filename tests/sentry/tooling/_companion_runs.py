"""Walk from the workflows to the paths the companion-present CI jobs run (rules C1 to C6).

ci/companion-runs.toml lists those paths as `[[cover]]` rows, the skip reasons that are not
companion skips as `[[skip]]` rows, and the companion-gated files with no runner yet as
`[[pending]]` rows. scripts/dev/_gates_skips.py reads the same file at gate time; this module
keeps it equal to the workflows. Pure functions over `_ci_lanes.Tree`, so a seeded case is a
modified copy of the real tree.

Derived set: every positional test path of every pytest command in a job that uses
./.github/actions/companion-env and starts on an automatic event, including the arguments after
`--` of scripts/ci/pytest_must_not_skip.py. A command with `-k` selects by name and covers
nothing. A node-id argument keeps its `::` part. `--deselect` is not read (V2-LOG).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from tests.sentry.ci_scan._shell_tokens import base, commands
from tests.sentry.tooling import _ci_lanes as lanes


def _gates_skips() -> ModuleType:
    """scripts/dev/_gates_skips.py, the one registry loader (also the gate's runtime audit)."""
    name = "_gates_skips"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, lanes.ROOT / "scripts/dev/_gates_skips.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


skips = _gates_skips()
Registry = skips.Registry
COMPANION_ENV = "./.github/actions/companion-env"
REGISTRY = "ci/companion-runs.toml"
RUNNER = "never: "
# The companion-gated files with no companion runner yet: the 17 tests/physical files of plan
# TEST-SPEED G1 (OQ1) and 2 tests/perf files the G1-rule audit found. `[[pending]]` may only
# shrink: growing it means editing this constant, which a reviewer sees.
FROZEN_PENDING: frozenset[str] = frozenset(
    {
        "tests/physical/test_c5c_i_unified_positional.py",
        "tests/physical/test_c6b_i_text_mask_unified.py",
        "tests/physical/test_c6c_i_text_redact_unified.py",
        "tests/physical/test_c8_ii_unified_when.py",
        "tests/physical/test_c8_iii_a_when_unified.py",
        "tests/physical/test_c8_iii_d2_unified_positional_when.py",
        "tests/physical/test_int_null_hash_unified_slice.py",
        "tests/physical/test_r1b_unified_group_key.py",
        "tests/physical/test_shadow_bucket_perturb.py",
        "tests/physical/test_shadow_categorical.py",
        "tests/physical/test_shadow_date_shift.py",
        "tests/physical/test_shadow_group_key.py",
        "tests/physical/test_shadow_mixed.py",
        "tests/physical/test_unified_route_evidence.py",
        "tests/physical/test_unified_slice_faker.py",
        "tests/physical/test_unified_slice_positional.py",
        "tests/physical/test_unified_slice_timings.py",
        "tests/perf/test_f4_mixed_capacity_smoke.py",
        "tests/perf/test_gap9_native_thread_grant_perf.py",
    }
)
_MUST_NOT_SKIP = "pytest_must_not_skip.py"
_OPT_WITH_VALUE = lanes._VALUE_OPTS | {"-m", "-o", "--allow-skip"}


def load(root: Path = lanes.ROOT) -> Registry:
    return skips.load_registry(root / REGISTRY)


def _test_args(cmd: list[str]) -> list[str] | None:
    """The arguments that follow pytest, or follow `--` of pytest_must_not_skip.py."""
    for i, tok in enumerate(cmd):
        if base(tok) == _MUST_NOT_SKIP:
            rest = cmd[i + 1 :]
            return rest[rest.index("--") + 1 :] if "--" in rest else []
    return lanes._pytest_args(cmd)


def _paths(args: list[str]) -> list[str]:
    """Positional test paths of one command, node ids intact; none when `-k` selects by name."""
    paths, i = [], 0
    while i < len(args):
        tok = args[i]
        if tok == "-k" or (tok.startswith("-k") and not tok.startswith("--")):
            return []
        if tok in _OPT_WITH_VALUE:
            i += 2
        elif tok.startswith("-"):
            i += 1
        else:
            paths.append(tok.rstrip("/"))
            i += 1
    return paths


def has_companion(job: dict[str, Any]) -> bool:
    return any(s.get("uses") == COMPANION_ENV for s in job.get("steps", []))


def companion_jobs(tree: lanes.Tree) -> list[tuple[str, str, dict[str, Any]]]:
    """(workflow, job key, job) of every job that has the companion and starts automatically."""
    out = []
    for name, doc in tree.workflows.items():
        events = lanes.workflow_events(doc)
        for key, job in doc.get("jobs", {}).items():
            if has_companion(job) and lanes.job_events(events, job) & lanes.AUTOMATIC:
                out.append((name, key, job))
    return out


def derived(tree: lanes.Tree) -> set[tuple[str, str]]:
    """(path, `workflow:job`) pairs the companion-present jobs run."""
    found = set()
    for name, key, job in companion_jobs(tree):
        for step in job.get("steps", []):
            for cmd in commands(step.get("run", "")):
                args = _test_args(cmd)
                if args is not None:
                    found |= {(p, f"{name}:{key}") for p in _paths(args)}
    return found


def _matches(root: Path, path: str) -> bool:
    """The tree holds this path: a file, a directory, a node id's file, or a glob that hits a file."""
    file = path.split("::", 1)[0]
    if any(ch in file for ch in "*?["):
        return any(root.glob(file))
    return (root / file).exists()


def _covers(cover: list[str], path: str) -> bool:
    """A cover row runs this pending path: the same path, a directory above it, or a node of it."""
    return any(path == c or path.startswith((c + "/", c + "::")) for c in cover if "*" not in c)


_OS_WORDS = (("ubuntu", "linux"), ("linux", "linux"), ("macos", "darwin"), ("windows", "win32"))


def job_os(job: dict[str, Any]) -> str | None:
    """The host OS a job's `runs-on` names, or None when no label says."""
    labels = job.get("runs-on", "")
    text = " ".join(labels if isinstance(labels, list) else [str(labels)]).lower()
    return next((os_ for word, os_ in _OS_WORDS if word in text), None)


def findings(tree: lanes.Tree, registry: Registry, root: Path = lanes.ROOT) -> list[str]:
    """Cross-checks of a loaded registry against the workflows (the schema is the loader's)."""
    cover = {(c.path, c.job) for c in registry.cover}
    pending = [p.path for p in registry.pending]
    want = derived(tree)
    out = [
        f"C1 {p} ({j}): a companion job runs it but the registry has no cover row"
        for p, j in sorted(want - cover)
    ]
    out += [f"C1 {p} ({j}): cover row that no companion job runs" for p, j in sorted(cover - want)]
    out += [
        f"C2 {p}: path not in the tree"
        for p in sorted({p for p in [c[0] for c in cover] + pending if not _matches(root, p)})
    ]
    covered = [c[0] for c in cover]
    out += [f"C3 {p}: pending but a cover row runs it" for p in pending if _covers(covered, p)]
    out += [
        f"C4 {p}: pending path is not in FROZEN_PENDING" for p in pending if p not in FROZEN_PENDING
    ]
    jobs = {f"{n}:{k}": j for n, d in tree.workflows.items() for k, j in d.get("jobs", {}).items()}
    for row in registry.skips:
        runner = row.runner
        if runner.startswith(RUNNER) and runner[len(RUNNER) :].strip():
            continue
        if runner not in jobs:
            out.append(
                f"C5 skip {row.reason!r}: runner {runner!r} is not never: <why> or a workflow:job"
            )
        elif has_companion(jobs[runner]):
            out.append(
                f"C6 skip {row.reason!r}: runner {runner!r} is a companion job; cover it by path"
            )
        elif row.kind != "host":
            continue  # an extra row: the job exists and is not a companion job
        elif (host := job_os(jobs[runner])) is None:
            out.append(f"C7 skip {row.reason!r}: runner {runner!r} has no recognised runs-on OS")
        elif host in row.skips_on:
            out.append(
                f"C7 skip {row.reason!r}: runner {runner!r} runs on {host}, "
                f"so the row cannot accept a skip on {host}"
            )
    return out
