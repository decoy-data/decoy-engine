"""Scanner behind the CI lock-install sentry (CI-E1): what a hosted job may install, and how.

The tests live in test_ci_lock_installs.py. Every workflow and composite action is scanned. The
rules, each seeded in the test file: one install recipe (the lock-env action), one uv pin (the
setup-uv action, pinned to a commit SHA), no unpinned index or project install by pip, no inline
parsing of uv.lock, a pip-audit leg that cannot be hidden, and explicit least-privilege
permissions. Order is checked by step index, not data flow: a step that deletes the venv between
install and use is not seen.

Shell parsing lives in ci_scan/_shell_tokens.py, one file shared byte-for-byte with the CLI
repository. Against the CI-E1 scanner (f2b7b3da) a 708-command differential scan shows only:
- reworded findings: an editable install reports `project install by pip (-e)` once, because
  `-e` now consumes its value instead of also reporting `.` or the path, and `--editable` is
  reported as `(-e)`;
- removed false positives: index options flagged on non-package commands (`ls -i`, `rm -f`), and
  `uv run --frozen sync` reported as an install;
- stricter, on purpose: index environment variables and `-f`/`--find-links`, the bodies of
  `bash -c "..."`, global options before pip and uv subcommands, `uv pip sync`, uv options this
  scanner does not know, and fetching `uv tool` and pipx verbs (`inject`, `upgrade`, ...).
`uv tool run` keeps its base rule: it needs `--frozen` or UV_FROZEN like `uv run`.
"""

from __future__ import annotations

import re
import tomllib
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from packaging.specifiers import SpecifierSet
from packaging.version import Version

from tests.sentry.ci_scan._shell_tokens import (
    EXACT_PIN,
    INDEX_OPTIONS,
    code_lines,
    env_mapping_index_names,
    index_env_names,
    is_package_command,
    parse_install_args,
    pip_install_args,
    tool_fetch,
    uv_run_findings,
    uv_subcommands,
)
from tests.sentry.ci_scan._shell_tokens import commands as shell_commands

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
CONSTRAINTS = ROOT / ".github" / "build-constraints.txt"
ACTIONS = ROOT / ".github" / "actions"
# The one reviewed list of advisories the audit may ignore; see ignore_findings.
IGNORES = ROOT / ".github" / "security-ignores.toml"
IGNORE_FIELDS = ("id", "package", "affected", "reason", "owner_decision", "review_by")
LOCK_ENV_USES = "./.github/actions/lock-env"
SETUP_UV_USES = "./.github/actions/setup-uv"
# `uv pip sync` installs a requirements file just as `uv sync` installs the project.
SYNC_SUBCOMMANDS = {"sync", "pip sync"}
VERSION = re.compile(r"\d+\.\d+\.\d+")
SETUP_UV_SHA = re.compile(r"astral-sh/setup-uv@[0-9a-f]{40}")

# Commands that need the engine installed (or its docs/typing toolchain) to mean anything.
CONSUMER_TOKENS = {"pytest", "sphinx-build", "mypy"}
CONSUMER_SUFFIXES = ("prove_regression.py", "scripts/test_flight.py")
_VENV_NAMES = ("UV_PROJECT_ENVIRONMENT", "DECOY_VENV")
_EXIT_ZERO = re.compile(r"\bexit(\s+(0|\"0\"|'0'))?\s*($|[;&|)}])")
_ERREXIT_OFF = re.compile(r"\bset\s+(\+e\b|\+o\s+errexit)")

# Write scopes the repo grants on purpose, keyed (workflow file, job name; "" = workflow level).
# A ratchet: it may shrink, and a new entry needs a reviewed change plus a reason here.
WRITE_ALLOWLIST: dict[tuple[str, str], frozenset[str]] = {
    ("benchmark.yml", ""): frozenset({"pull-requests"}),  # posts the regression comment
    ("docs.yml", "deploy"): frozenset({"pages", "id-token"}),  # Pages deploy, main push only
    ("native-companion-release.yml", "sign-publish"): frozenset({"contents"}),  # makes the release
    # Posts the engine-gate/verdict commit status; dispatch only, owner-guarded (decided 2026-11-17).
    ("gate-selfhosted.yml", "gate-verdict"): frozenset({"statuses"}),
}
# The one self-hosted job that may bootstrap without the lock-env action: the merge gate, which runs
# on a Linux decoy-gate runner.
MAC_GATE = ("gate-selfhosted.yml", "gate", ["self-hosted", "decoy-gate", "Linux"])


def _step_text(step: dict[str, Any]) -> str:
    """The shell a step runs: its `run:` plus the `with.run` of a CodSpeed action step."""
    parts = []
    if isinstance(step.get("run"), str):
        parts.append(step["run"])
    uses = str(step.get("uses", ""))
    with_run = (step.get("with") or {}).get("run")
    if uses.startswith("CodSpeedHQ/action") and isinstance(with_run, str):
        parts.append(with_run)
    return "\n".join(parts)


def _is_consumer(cmd: list[str]) -> bool:
    if pip_install_args(cmd) is not None:
        return False
    return any(t in CONSUMER_TOKENS or t.endswith(CONSUMER_SUFFIXES) for t in cmd)


def _is_lock_install(cmd: list[str]) -> bool:
    if any(t.endswith("bootstrap.sh") for t in cmd):
        return True
    return bool(SYNC_SUBCOMMANDS & set(uv_subcommands(cmd))) and "--frozen" in cmd


def _wheel_vars(text: str) -> set[str]:
    """Shell variables holding a built wheel: assigned a `*.whl` value, or derived from one."""
    assigns = re.findall(r"(?m)^\s*(?:export\s+)?(\w+)=(.*)$", re.sub(r"\\\n\s*", " ", text))
    known: set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, value in assigns:
            derived = ".whl" in value or any(re.search(rf"\${{?{v}\b", value) for v in known)
            if derived and name not in known:
                known.add(name)
                changed = True
    return known


def _path_finding(arg: str, wheels: set[str]) -> str | None:
    """A path-like install argument is fine only as a built wheel or the native companion."""
    if arg == "." or re.search(r"(^|/)\.\[", arg):
        return f"project install by pip ({arg})"
    if arg.endswith(".whl") or any(c.startswith("decoy-engine-native") for c in arg.split("/")):
        return None
    names = re.findall(r"\$\{?(\w+)", arg)
    if names and all(n in wheels for n in names):
        return None
    return f"project install by pip ({arg})"


def _requirement_findings(args: list[str], wheels: set[str]) -> list[str]:
    parsed = parse_install_args(args)
    findings = ["pip install -r reads an unlocked requirements file" for _ in parsed.requirements]
    findings += [f"package index override ({opt})" for opt in parsed.index_overrides]
    findings += ["project install by pip (-e)" for _ in parsed.editables]
    for arg in parsed.positionals:
        if arg.startswith((".", "/", "$", "~")) or ("/" in arg and "==" not in arg):
            if msg := _path_finding(arg, wheels):
                findings.append(msg)
        elif not EXACT_PIN.fullmatch(arg):
            findings.append(f"requirement is not an exact == pin ({arg})")
    return findings


def _tool_findings(cmd: list[str]) -> list[str]:
    """uvx, `uv tool install|run` and pipx fetch a tool from the index: pin it exactly."""
    fetch = tool_fetch(cmd)
    if fetch is None:
        return []
    skip = False
    for arg in fetch[1]:
        if skip:
            skip = False
            continue
        if arg in {"--python", "-p", "--with", "--from", *INDEX_OPTIONS}:
            skip = True
            continue
        if arg.startswith("-"):
            continue
        return [] if EXACT_PIN.fullmatch(arg) else [f"tool is not an exact == pin ({arg})"]
    return ["tool command names no package"]


def _misc_findings(cmd: list[str]) -> list[str]:
    findings = _tool_findings(cmd)
    subs = set(uv_subcommands(cmd))
    if "lock" in subs and "--check" not in cmd:
        findings.append("uv lock without --check re-resolves the lock")
    if is_package_command(cmd):
        findings += [f"package index override ({t})" for t in cmd if t in INDEX_OPTIONS]
    findings += [f"index environment variable ({n})" for n in index_env_names(cmd)]
    for sub in sorted(subs & {"add", "remove"}):
        findings.append(f"uv {sub} edits the dependency set")
    return findings


def _writes_venv_env(text: str) -> bool:
    """True when step text puts the venv variables into $GITHUB_ENV: one line or a heredoc."""
    names = "|".join(_VENV_NAMES)
    if re.search(rf"({names})=.*GITHUB_ENV", text):
        return True
    heredoc = r"(?m)^([^\n]*)<<-?\s*['\"]?(\w+)['\"]?([^\n]*)\n(.*?)\n\s*\2\b"
    for m in re.finditer(heredoc, text, re.S):
        if "GITHUB_ENV" in m.group(1) + m.group(3) and re.search(rf"({names})=", m.group(4)):
            return True
    return False


def _env_sets_venv(*envs: Any) -> bool:
    return any(n in (env or {}) for env in envs for n in _VENV_NAMES)


def _frozen_env(wf: dict[str, Any], job: dict[str, Any]) -> bool:
    return any(str((env or {}).get("UV_FROZEN")) == "1" for env in (wf.get("env"), job.get("env")))


def is_mac_gate(name: str, job_name: str, job: dict[str, Any]) -> bool:
    """The exact job allowed to bootstrap on a self-hosted runner: workflow, job and labels all match."""
    return (name, job_name, job.get("runs-on")) == MAC_GATE


def _pyarrow_findings(commands: list[list[list[str]]], texts: list[str]) -> list[str]:
    """(f): a parity-smoke job may install pyarrow only as `pyarrow==$VAR`, read from uv.lock."""
    if not any("parity_smoke.py" in t for t in texts):
        return []
    findings: list[str] = []
    lock_read = any("lock_version.sh" in t for t in texts)
    for step_cmds in commands:
        for cmd in step_cmds:
            for arg in pip_install_args(cmd) or []:
                if not arg.startswith("pyarrow"):
                    continue
                if not re.fullmatch(r"pyarrow==\$\{?[A-Za-z_]+\}?", arg):
                    findings.append(
                        f"parity smoke installs pyarrow other than the lock-read pin ({arg})"
                    )
                elif not lock_read:
                    findings.append("parity smoke pyarrow pin is not read by lock_version.sh")
    return findings


def _step_findings(
    job_name: str, step: dict[str, Any], text: str, cmds: list[list[str]], role: str
) -> list[str]:
    """Findings that need only one step: venv env copies, inline lock parsing, index and pip use."""
    findings: list[str] = []
    if role == "workflow":
        if _writes_venv_env(text) or _env_sets_venv(step.get("env")):
            findings.append(f"{job_name}: copies the venv env block; use {LOCK_ENV_USES}")
    if any("uv.lock" in line for line in code_lines(text)):
        findings.append(f"{job_name}: inline lock parsing; use scripts/dev/lock_version.sh")
    wheels = _wheel_vars(text)
    findings += [
        f"{job_name}: index environment variable ({n}) in env"
        for n in env_mapping_index_names(step.get("env"))
    ]
    for cmd in cmds:
        findings += [f"{job_name}: {m}" for m in _misc_findings(cmd)]
        args = pip_install_args(cmd)
        if args is not None:
            findings += [f"{job_name}: {m}" for m in _requirement_findings(args, wheels)]
        if SYNC_SUBCOMMANDS & set(uv_subcommands(cmd)) and "--frozen" not in cmd:
            findings.append(f"{job_name}: uv sync without --frozen")
    return findings


LOCAL_ACTION_PREFIX = "./.github/actions/"


def expand_steps(
    steps: list[dict[str, Any]], actions_dir: Path = ACTIONS, _seen: frozenset[str] = frozenset()
) -> list[dict[str, Any]]:
    """The steps with every `uses: ./.github/actions/<x>` step followed by that action's own steps.

    The `uses` step stays in place, so order is kept; a composite action that wraps lock-env or a
    build-constrained install is therefore inspected through its steps for every caller.
    """
    out: list[dict[str, Any]] = []
    for st in steps:
        out.append(st)
        uses = str(st.get("uses", ""))
        if not uses.startswith(LOCAL_ACTION_PREFIX) or uses in _seen:
            continue
        found = next((actions_dir / uses[len(LOCAL_ACTION_PREFIX) :]).glob("action.y*ml"), None)
        if found is None:
            continue
        inner = (yaml.safe_load(found.read_text(encoding="utf-8")).get("runs") or {}).get("steps")
        out += expand_steps(inner or [], actions_dir, _seen | {uses})
    return out


def missing_local_actions(steps: list[dict[str, Any]], actions_dir: Path = ACTIONS) -> list[str]:
    """Local `uses` references that name no action.yml, so a typo cannot hide a step from the scan."""
    return sorted(
        {
            str(st["uses"])
            for st in steps
            if str(st.get("uses", "")).startswith(LOCAL_ACTION_PREFIX)
            and next(
                (actions_dir / str(st["uses"])[len(LOCAL_ACTION_PREFIX) :]).glob("action.y*ml"),
                None,
            )
            is None
        }
    )


def has_build_constraint(steps: list[dict[str, Any]], actions_dir: Path = ACTIONS) -> bool:
    return any(
        "--build-constraint .github/build-constraints.txt" in _step_text(s)
        for s in expand_steps(steps, actions_dir)
    )


def scan_workflow(wf: dict[str, Any], *, role: str = "workflow", name: str = "") -> list[str]:
    """Every lock-install violation in one parsed workflow, as `job: message` strings.

    One install recipe: only the lock-env composite action syncs, bootstraps or writes the venv
    env, and only the setup-uv composite action names astral-sh/setup-uv. Every other job uses
    those actions. `role` is "lock-env" or "setup-uv" when scanning that action itself; `name` is
    the workflow file name, used for the one Mac-gate exemption."""
    findings: list[str] = []
    if role == "workflow" and _env_sets_venv(wf.get("env")):
        findings.append("workflow: copies the venv env block; use " + LOCK_ENV_USES)
    findings += [
        f"workflow: index environment variable ({n}) in env"
        for n in env_mapping_index_names(wf.get("env"))
    ]
    for job_name, job in (wf.get("jobs") or {}).items():
        steps = job.get("steps") or []
        frozen_env = _frozen_env(wf, job)
        findings += [
            f"{job_name}: local action {u} has no action.yml"
            for u in missing_local_actions(expand_steps(steps))
        ]
        texts = [_step_text(s) for s in steps]
        commands = [shell_commands(t) for t in texts]
        locked_at: int | None = None
        exempt = is_mac_gate(name, job_name, job)
        # A step that runs a local composite action counts through that action's own steps.
        uses_uv = any(
            str(st.get("uses", "")) in {LOCK_ENV_USES, SETUP_UV_USES} for st in expand_steps(steps)
        )
        if role == "workflow" and _env_sets_venv(job.get("env")):
            findings.append(f"{job_name}: copies the venv env block; use {LOCK_ENV_USES}")
        findings += [
            f"{job_name}: index environment variable ({n}) in env"
            for n in env_mapping_index_names(job.get("env"))
        ]
        for index, step_cmds in enumerate(commands):
            wraps_lock = any(
                str(inner.get("uses", "")) == LOCK_ENV_USES
                for inner in expand_steps([steps[index]])
            )
            if wraps_lock and locked_at is None:
                locked_at = index
            findings += _step_findings(job_name, steps[index], texts[index], step_cmds, role)
            for cmd in step_cmds:
                installs = SYNC_SUBCOMMANDS & set(uv_subcommands(cmd)) or any(
                    t.endswith("bootstrap.sh") for t in cmd
                )
                if role == "workflow" and not exempt and installs:
                    findings.append(f"{job_name}: installs outside {LOCK_ENV_USES}")
                if role == "workflow" and ("uv" in cmd or "uvx" in cmd) and not uses_uv:
                    findings.append(f"{job_name}: runs uv without the setup-uv or lock-env action")
                findings += [
                    f"{job_name}: {m}" for m in uv_run_findings(cmd, frozen_env=frozen_env)
                ]
                if _is_lock_install(cmd) and locked_at is None:
                    locked_at = index
                if _is_consumer(cmd) and (locked_at is None or locked_at > index):
                    findings.append(
                        f"{job_name}: step {index} runs a consumer before any lock install"
                    )
        findings += [f"{job_name}: {m}" for m in _pyarrow_findings(commands, texts)]
        for step in steps:
            uses = str(step.get("uses", ""))
            if not uses.startswith("astral-sh/setup-uv"):
                continue
            if not VERSION.fullmatch(str((step.get("with") or {}).get("version", ""))):
                findings.append(f"{job_name}: setup-uv version is not an exact x.y.z")
            if not SETUP_UV_SHA.fullmatch(uses):
                findings.append(f"{job_name}: setup-uv is not pinned to a commit SHA")
            if role != "setup-uv":
                findings.append(f"{job_name}: raw setup-uv; use {SETUP_UV_USES}")
    return sorted(set(findings))


def _action_as_workflow(name: str, path: Path | None = None) -> dict[str, Any]:
    if path is None:
        path = next((ACTIONS / name).glob("action.y*ml"))
    action = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {"jobs": {name: {"steps": (action.get("runs") or {}).get("steps") or []}}}


def scan_actions(actions_dir: Path) -> dict[str, list[str]]:
    """Scan every composite action under `actions_dir`, found by glob, not by a known list."""
    bad: dict[str, list[str]] = {}
    for path in sorted(actions_dir.glob("**/action.y*ml")):
        name = path.parent.name
        role = name if name in {"lock-env", "setup-uv"} else "workflow"
        if found := scan_workflow(_action_as_workflow(name, path), role=role):
            bad[name] = found
    return bad


def _real_workflows() -> dict[str, dict[str, Any]]:
    return {
        p.name: yaml.safe_load(p.read_text(encoding="utf-8"))
        for p in sorted(WORKFLOWS.glob("*.yml"))
    }


# --- permissions ----------------------------------------------------------------


def _write_scopes(perms: Any) -> set[str] | None:
    """Scopes granted beyond read in one permissions value; None when it is not a mapping."""
    if not isinstance(perms, dict):
        return None
    return {str(k) for k, v in perms.items() if str(v) not in {"read", "none"}}


def permission_findings(
    name: str,
    wf: dict[str, Any],
    allowlist: dict[tuple[str, str], frozenset[str]] | None = None,
) -> list[str]:
    """A workflow declares top-level permissions, and only allowlisted places hold write scopes."""
    allow = WRITE_ALLOWLIST if allowlist is None else allowlist
    findings: list[str] = []
    places: dict[str, Any] = {"": wf.get("permissions")}
    for job_name, job in (wf.get("jobs") or {}).items():
        if "permissions" in job:
            places[job_name] = job["permissions"]
    if not isinstance(places[""], dict):
        findings.append(f"{name}: no top-level permissions mapping (got {places['']!r})")
    for place, perms in places.items():
        if place == "" and not isinstance(perms, dict):
            continue
        scopes = _write_scopes(perms)
        label = f"{name} {place or 'workflow'}"
        if scopes is None:
            findings.append(f"{label}: permissions is not a mapping ({perms!r})")
            continue
        if extra := scopes - allow.get((name, place), frozenset()):
            findings.append(f"{label}: holds write scopes {sorted(extra)} outside the allowlist")
    return findings


# --- pip-audit ------------------------------------------------------------------


def _supported_minors() -> set[str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    spec = SpecifierSet(data["project"]["requires-python"])
    return {f"3.{n}" for n in range(0, 40) if Version(f"3.{n}") in spec}


def _hides_failure(value: Any) -> bool:
    """continue-on-error is allowed only as a literal false."""
    return value not in (False, "false")


def _audit_command_findings(cmd: list[str]) -> list[str]:
    findings: list[str] = []
    if "-r" not in cmd or "--require-hashes" not in cmd:
        findings.append("a pip-audit call lacks -r or --require-hashes")
    if "--strict" not in cmd:
        findings.append("a pip-audit call lacks --strict")
    if not any(re.fullmatch(r"pip-audit==\d+(\.\d+)*", t) for t in cmd):
        findings.append("pip-audit is not pinned to an exact version")
    return findings


def ignored_ids(cmd: list[str]) -> tuple[list[str], list[str]]:
    """(advisory ids a pip-audit call ignores, findings for flag forms that name no id).

    argparse accepts any prefix of a long flag, so every token starting `--ig` counts."""
    ids: list[str] = []
    bad: list[str] = []
    for i, tok in enumerate(cmd):
        if not tok.startswith("--ig"):
            continue
        flag, eq, value = tok.partition("=")
        if flag != "--ignore-vuln":
            bad.append(f"unrecognised ignore flag {tok!r}")
            continue
        value = value if eq else (cmd[i + 1] if i + 1 < len(cmd) else "")
        if value:
            ids.append(value)
        else:
            bad.append("--ignore-vuln names no advisory id")
    return ids, bad


def load_ignores(path: Path = IGNORES) -> list[dict[str, Any]]:
    """The reviewed ignore entries; an absent file is an empty list."""
    if not path.is_file():
        return []
    with path.open("rb") as fh:
        return list(tomllib.load(fh).get("ignore") or [])


# One whole-string rule for an advisory id, applied to the workflow and the file alike, so a shell
# variable can never stand in for an id the file names.
ADVISORY_ID = re.compile(r"CVE-\d{4}-\d{4,}|PYSEC-\d{4}-\d+|GHSA(-[0-9a-z]{4}){3}")


def _is_advisory_id(value: object) -> bool:
    return isinstance(value, str) and ADVISORY_ID.fullmatch(value) is not None


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def ignore_findings(used: set[str], entries: list[dict[str, Any]], today: date) -> list[str]:
    """--ignore-vuln is allowed only for ids in the reviewed file, and the file may hold nothing else.

    Each entry carries every IGNORE_FIELDS value, its dates are real dates, and review_by has not
    passed (an expired exception goes red until someone re-reviews it). An id in the file that the
    workflow does not ignore is a finding too, so the file cannot drift from the workflow."""
    findings: list[str] = []
    listed: set[str] = set()
    for entry in entries:
        raw_id = entry.get("id")
        name = raw_id if isinstance(raw_id, str) else "?"
        listed.add(name)
        if not _is_advisory_id(raw_id):
            findings.append(f"ignore entry id {name!r} is not a literal advisory id")
        for f in IGNORE_FIELDS[1:4]:
            if not _is_text(entry.get(f)):
                findings.append(f"ignore entry {name} {f} lacks a non-blank string")
        for f in ("owner_decision", "review_by"):
            if type(entry.get(f)) is not date:
                findings.append(f"ignore entry {name} {f} lacks a date")
        review_by = entry.get("review_by")
        if type(review_by) is date and review_by < today:
            findings.append(f"ignore entry {name} review_by {review_by} has passed")
    findings += [
        f"the audit ignores {i!r}, which is not a literal advisory id"
        for i in sorted(used)
        if not _is_advisory_id(i)
    ]
    findings += [
        f"the audit ignores {i}, which is not in security-ignores.toml"
        for i in sorted(used - listed)
    ]
    findings += [
        f"security-ignores.toml lists {i}, which the audit does not ignore"
        for i in sorted(listed - used)
    ]
    return findings


def _audit_legs(job: dict[str, Any], step: dict[str, Any], cmd: list[str]) -> list[str]:
    """The interpreter of the audit command must come from the job matrix, which must be all minors."""
    strategy = job.get("strategy") or {}
    matrix = strategy.get("matrix") or {}
    findings: list[str] = []
    if strategy.get("fail-fast") is not False:
        findings.append("pip-audit matrix needs fail-fast: false so every leg reports")
    if {"include", "exclude"} & set(matrix):
        findings.append("pip-audit matrix uses include/exclude, which can drop a leg")
    py = cmd[cmd.index("--python") + 1] if "--python" in cmd[:-1] else ""
    var = re.fullmatch(r"\$\{?(\w+)\}?", py)
    source = str((step.get("env") or {}).get(var.group(1), "")) if var else ""
    key = re.fullmatch(r"\$\{\{\s*matrix\.(\w+)\s*\}\}", source)
    if not key or not isinstance(matrix.get(key.group(1)), list):
        findings.append("the pip-audit interpreter is not taken from the job matrix")
        return findings
    legs = {str(v) for v in matrix[key.group(1)]}
    if legs != _supported_minors():
        findings.append(
            f"audited interpreters {sorted(legs)} != supported {sorted(_supported_minors())}"
        )
    return findings


def _one_bare_command(text: str) -> bool:
    """True when a step's run text is exactly one command with no wrapper, pipe, `if` or `exit`."""
    lines, cmds = code_lines(text), shell_commands(text)
    bare = re.sub(r"\"[^\"]*\"|'[^']*'", "", lines[0]) if lines else ""
    return not (
        len(lines) != 1 or len(cmds) != 1 or re.search(r"[|;&!(]|^\s*(if|for|while|exit)\b", bare)
    )


def hiding_findings(job: dict[str, Any], target: int | None, noun: str, what: str) -> list[str]:
    """How the named step of a required job could be hidden: `exit 0`, `set +e`, `continue-on-error`
    at job or step level, a job or step `if`, or a wrapper (`||`, `;`, a pipe) around its command.

    `target` is the step index of the check (None when it cannot be found), `noun` names it in
    messages and `what` names what a hiding form would hide. Every step of the job is scanned for
    `exit 0` and `set +e`. Shared by the pip-audit lane and the Faker output-lock lane."""
    findings: list[str] = []
    steps = job.get("steps") or []
    for text in (_step_text(s) for s in steps):
        code = "\n".join(code_lines(text))
        if _EXIT_ZERO.search(code):
            findings.append(f"a step exits 0 explicitly, which can hide {what}")
        if _ERREXIT_OFF.search(code):
            findings.append(f"a step turns off errexit (set +e), which can hide {what}")
    for holder, label in [(job, "job")] + [(s, "step") for s in steps]:
        if "continue-on-error" in holder and _hides_failure(holder["continue-on-error"]):
            findings.append(f"continue-on-error at {label} level hides {what}")
    if "if" in job:
        findings.append(f"a job-level `if` can skip the {noun}")
    if target is not None:
        if "if" in steps[target]:
            findings.append(f"a step-level `if` can skip the {noun}")
        if not _one_bare_command(_step_text(steps[target])):
            findings.append(
                f"the {noun} step must be one bare command (no wrapper, pipe, `if`, `||`)"
            )
    return findings


def audit_findings(
    job: dict[str, Any],
    entries: list[dict[str, Any]] | None = None,
    today: date | None = None,
) -> list[str]:
    """pip-audit reads an exported lock, with hashes, once per supported Python, and cannot be hidden.

    One bare command per matrix leg: a wrapper (`||`, `;`, `&&`, a pipe, `if`), `exit 0`,
    `set +e`, a step `if`, or `continue-on-error` at step or job level would turn a red audit
    green, so each is a finding. The scan covers every step of the job, not only the audit step."""
    findings: list[str] = []
    steps = job.get("steps") or []
    texts = [_step_text(s) for s in steps]
    all_cmds = [c for t in texts for c in shell_commands(t)]
    audit_steps = [i for i, t in enumerate(texts) if "pip-audit" in " ".join(code_lines(t))]
    audits = [c for c in all_cmds if any(re.fullmatch(r"pip-audit(==[\d.]+)?", t) for t in c)]
    if not any("uv" in c and "export" in c and "--frozen" in c for c in all_cmds):
        findings.append("no `uv export --frozen` step")
    if len(audit_steps) != 1 or len(audits) != 1:
        findings.append(
            f"want exactly one pip-audit step and command, got {len(audit_steps)}/{len(audits)}"
        )
    target = audit_steps[0] if len(audit_steps) == 1 else None
    findings += hiding_findings(job, target, "audit", "the audit result")
    if target is not None:
        cmds = shell_commands(texts[target])
        if _one_bare_command(texts[target]) and cmds[0][0] not in {"uvx", "pip-audit", "uv"}:
            findings.append("the audit command must start with uvx, uv or pip-audit")
        if len(cmds) == 1:
            findings += _audit_legs(job, steps[target], cmds[0])
    used: set[str] = set()
    for c in audits:
        findings += _audit_command_findings(c)
        ids, bad = ignored_ids(c)
        used.update(ids)
        findings += bad
    findings += ignore_findings(
        used, load_ignores() if entries is None else entries, today or date.today()
    )
    return sorted(set(findings))
