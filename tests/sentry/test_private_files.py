"""Sentry: private files go through `fileaccess.write_private`; no late or swallowed chmod.

A file holding credentials, key material or an engine copy of real data must be 0600 from
creation: write-then-chmod leaves a readable window, and an `except: pass` around a chmod hides
a file left open (plan "Private files": create 0600, fsync, replace).

Each registry row whose sink can create or write a file carries a `disposition`: `private`
(credentials, key material, engine copies of real data: payloads, staged sources, spill and
scratch files, vault and key files), `public` (a declared job output at a caller target, a log,
a shipped artifact) or `read` (the call never creates or writes a file). `read` is plan drift,
kept because the `open`, `os.open` and `pyarrow.OSFile` rows mix reads and writes; a `read` row
whose call passes a write mode, non-`os.O_*` or write flags, or writes anywhere but an
in-memory buffer is a finding.

Rules (findings carry path, line, qualname and rule id): P1 a creating-sink row without a valid
disposition, or a false `read`; P2 a `private` row not in the shrink-only baseline
`baselines/private-file-sinks.json` (stale keys fail); P3 a chmod or fchmod in a `try` body
whose `OSError`/`PermissionError`/`Exception`/bare handler is only `pass`, `...` or
`continue`; P4 a chmod (not fchmod) outside `decoy_engine/fileaccess/` whose mode has no
execute bit or is not a constant.

P5 an `os.open` that creates a file with mode 0600 and no `O_NOFOLLOW`, flags read
through `os.O_*` and `_osflags.X` (mapped by `POSIX_NAME`; a module-level or local name is
followed to its assignment). Limits of P5: an `import os as o` or `from os import O_CREAT`
alias is not resolved (only the `os.` and `_osflags.` spellings are read); a flags or mode
argument that is not a literal expression or a followed name (a call result, a parameter, a
conditional) is not read, so that open is skipped; and on Windows `_osflags.NOFOLLOW` is 0, so
the rule proves the flag is spelled, not that it protects there (the Windows arm of a private
create is `create_owner_only_file`, EW4).

P2 also skips a private row whose write is routed (`routed_keys`), and only when it is written
in one of three exact forms (`is_routed`), each looking at the sink statement and the one just
before it: H1 `h = open_private(p)` then a Parquet or Arrow writer given `h`; H2 the writer is
the first statement of `with open_private(p) as h:`; C `t = precreate_private(p)` then
`conn.execute(f"COPY ... TO ? ({PRIVATE_COPY})", [t])`, one COPY statement with one `?`. The
helper and the option constant are bare names that resolve through imports to the engine's own
and are bound nowhere else in the module (`RoutedNames`). Any other spelling stays a P2 finding.

Named limits: outside form C `duckdb.connection.execute` SQL is not read, so those
dispositions are the hand review's; a `?` inside an interpolated SQL part is not read (DuckDB
fails the statement on a count mismatch); P3 and P4 see what the file-access scan
(`tests/sentry/fa/`, reused here) records (`os.chmod`, `os.fchmod`, `.chmod()` on a known
`Path`); `os.lchmod` is not in its sink set.
"""

from __future__ import annotations

import ast
import json
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pytest

from decoy_engine.execution.out_of_core._duckdb import PRIVATE_COPY
from decoy_engine.fileaccess._osflags import POSIX_NAME
from tests.sentry._routed_writes import SEEDED_NAMES, routed_keys
from tests.sentry.fa.rules import load_registry
from tests.sentry.fa.scan import Site, scan_tree

HERE = Path(__file__).parent
SRC = HERE.parents[1] / "src"
REGISTRY = HERE / "file_access_registry.toml"
SINKS_JSON = HERE / "baselines" / "private-file-sinks.json"
SEEDED = HERE / "fixtures" / "private_files"
EXEMPT_PREFIX = "decoy_engine/fileaccess/"

CREATING_SINKS = frozenset(
    [
        "open",
        "builtins.open",
        "io.open",
        "os.open",
        "Path.open",
        "Path.write_text",
        "Path.write_bytes",
        "tempfile.mkstemp",
        "tempfile.NamedTemporaryFile",
        "pyarrow.parquet.write_table",
        "pyarrow.parquet.ParquetWriter",
        "pyarrow.OSFile",
        "pyarrow.ipc.new_stream",
        "pyarrow.ipc.new_file",
        "joblib.dump",
        "logging.handlers.RotatingFileHandler",
        "duckdb.connection.execute",
    ]
)
DISPOSITIONS = frozenset({"public", "private", "read"})
READABLE_SINKS = frozenset(
    ["open", "builtins.open", "io.open", "os.open", "Path.open", "pyarrow.OSFile"]
)
MODE_SINKS = frozenset({"os.chmod", "os.lchmod", "os.fchmod", "Path.chmod", "Path.lchmod"})
SWALLOWED = frozenset({"OSError", "PermissionError", "Exception", "BaseException"})
IN_MEMORY = ("BufferOutputStream", "BytesIO")
WRITE_FLAGS = frozenset({"O_CREAT", "O_WRONLY", "O_RDWR", "O_TRUNC", "O_APPEND"})


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    function: str
    rule: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line} {self.function} {self.rule}"


Key = tuple[str, str, str, int]


def registry_key(key: Key) -> str:
    return "entry::" + "::".join(str(p) for p in key)


# -- P1 and P2: registry dispositions ---------------------------------------------------------


def _mode_arg(node: ast.Call, index: int, name: str = "mode") -> ast.AST | None:
    for kw in node.keywords:
        if kw.arg == name:
            return kw.value
    return node.args[index] if len(node.args) > index else None


FLAG_MODULES = ("os", "_osflags")


def _flag_name(node: ast.Attribute) -> str:
    """`os.O_X` and `_osflags.X` both name the POSIX flag `O_X`; anything else names itself."""
    if isinstance(node.value, ast.Name) and node.value.id == "_osflags":
        return POSIX_NAME.get(node.attr, node.attr)
    return node.attr


def _writes(site: Site) -> bool:
    """True when a readable sink's call passes a write mode or write flags (fail closed)."""
    node = site.node
    if not node.args and not node.keywords:
        return False  # the sink named as a value; vetted where it is called
    # `_call(os.open, ...)` records the wrapper call as the site (fa/scan.py), so the sink's
    # own positional arguments start one later, as fa/rules.py reads them.
    shift = 1 if isinstance(node.func, ast.Name) and node.func.id == "_call" else 0
    if site.sink == "os.open":
        flags = _mode_arg(node, 1 + shift, "flags")
        if flags is None:
            return True
        for sub in ast.walk(flags):
            if isinstance(sub, ast.Attribute) and _flag_name(sub) in WRITE_FLAGS:
                return True
            if isinstance(sub, ast.Name) and sub.id not in FLAG_MODULES:
                return True  # a named flag set the scan cannot read
        return False
    index = (0 if site.sink == "Path.open" else 1) + shift
    mode = _mode_arg(node, index)
    if mode is None:
        return False
    if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
        return True
    return any(c in mode.value for c in "wax+")


def _in_memory(site: Site) -> bool:
    """A writer whose destination is a local bound to an in-memory buffer creates no file."""
    node, info = site.node, site.scope_info
    index = 1 if site.sink in {"pyarrow.parquet.write_table", "joblib.dump"} else 0
    dest = node.args[index] if len(node.args) > index else None
    if not isinstance(dest, ast.Name) or info is None:
        return False
    value = info.assigned.get(dest.id)
    return isinstance(value, ast.Call) and ast.unparse(value.func).endswith(IN_MEMORY)


def _read_is_false(site: Site | None, sink: str) -> bool:
    """A `read` row whose call can create or write a file (fail closed)."""
    if sink == "duckdb.connection.execute":
        return False  # the SQL is not read: the hand review decides (named limit)
    if site is None:
        return True
    if sink in READABLE_SINKS:
        return _writes(site)
    return not _in_memory(site)


# -- routed writes: the recognition rule (plan 6.6) --------------------------------------------

HANDLE_WRITERS = {
    "pyarrow.parquet.write_table": (1, "where"),
    "pyarrow.parquet.ParquetWriter": (0, "where"),
    "pyarrow.ipc.new_file": (0, "sink"),
    "pyarrow.ipc.new_stream": (0, "sink"),
}
PATH_WRITERS = frozenset({"pyarrow.ipc.new_file", "pyarrow.ipc.new_stream"})
COPY_SINK = "duckdb.connection.execute"
COPY_OPTIONS = frozenset({"FORMAT", "USE_TMP_FILE"})
DYNAMIC_PART = "\0"


def _call_name(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    return func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)


def _bindings(scope: ast.AST, name: str) -> list[ast.AST | None]:
    """Every binding of `name` in the function: its value node, or None for a non-assignment."""
    found: list[ast.AST | None] = []
    for node in ast.walk(scope):
        if (isinstance(node, ast.arg) and node.arg == name) or (
            isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names
        ):
            found.append(None)
        elif isinstance(node, ast.Assign) and any(
            isinstance(n, ast.Name) and n.id == name for t in node.targets for n in ast.walk(t)
        ):
            found.append(node.value)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and (
            isinstance(node.target, ast.Name) and node.target.id == name
        ):
            found.append(getattr(node, "value", None))
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            if any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(node.optional_vars)):
                found.append(node.context_expr)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and any(
            isinstance(n, ast.Name) and n.id == name for n in ast.walk(node.target)
        ):
            found.append(None)
        elif isinstance(node, ast.NamedExpr) and node.target.id == name:
            found.append(node.value)
    return found


def _bound_once_by(scope: ast.AST, name: str, helper: str) -> bool:
    bound = _bindings(scope, name)
    return len(bound) == 1 and bound[0] is not None and _call_name(bound[0]) == helper


def _name_arg(node: ast.Call, index: int, keyword: str) -> str | None:
    arg = next((k.value for k in node.keywords if k.arg == keyword), None)
    if arg is None and len(node.args) > index:
        arg = node.args[index]
    return arg.id if isinstance(arg, ast.Name) else None


def _touches_path(scope: ast.AST, name: str) -> bool:
    """`unlink`, `os.remove` or `open` is called on, or with, the name anywhere in the function."""
    for node in ast.walk(scope):
        if not isinstance(node, ast.Call):
            continue
        if _call_name(node) not in {"unlink", "remove", "open"}:
            continue
        parts = [node.func, *node.args, *(k.value for k in node.keywords)]
        if any(isinstance(n, ast.Name) and n.id == name for p in parts for n in ast.walk(p)):
            return True
    return False


def _sql_text(node: ast.AST, path_name: str) -> str | None:
    """The statement text: the PRIVATE_COPY constant resolved, the path name marked, every
    other interpolation marked dynamic."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if not isinstance(node, ast.JoinedStr):
        return None
    out: list[str] = []
    for part in node.values:
        if isinstance(part, ast.Constant):
            out.append(str(part.value))
            continue
        inner = part.value if isinstance(part, ast.FormattedValue) else None
        if isinstance(inner, ast.Name) and inner.id in {"PRIVATE_COPY", "_PRIVATE_COPY"}:
            out.append(PRIVATE_COPY)
        elif isinstance(inner, ast.Name) and inner.id == path_name:
            out.append("'<path>'")
        else:
            out.append(DYNAMIC_PART)
    return "".join(out)


def _copy_options_ok(sql: str) -> bool:
    """The COPY ends in an option list that names `USE_TMP_FILE false` and nothing unknown."""
    if "COPY" not in sql.upper() or DYNAMIC_PART in sql[sql.rfind("(") :]:
        return False
    tail = sql[sql.rfind("(") + 1 :].rstrip().rstrip(")")
    options: dict[str, str] = {}
    for item in tail.split(","):
        words = item.split()
        if len(words) != 2 or words[0].upper() in options:
            return False
        options[words[0].upper()] = words[1].lower()
    return set(options) <= COPY_OPTIONS and options.get("USE_TMP_FILE") == "false"


def _copy_path_name(node: ast.Call) -> str | None:
    """The one `Name` handed to the COPY as its target: a `?` parameter or an interpolation."""
    params = node.args[1] if len(node.args) > 1 else None
    if isinstance(params, (ast.List, ast.Tuple)) and len(params.elts) == 1:
        only = params.elts[0]
        return only.id if isinstance(only, ast.Name) else None
    if params is None and node.args and isinstance(node.args[0], ast.JoinedStr):
        names = [
            p.value.id
            for p in node.args[0].values
            if isinstance(p, ast.FormattedValue)
            and isinstance(p.value, ast.Name)
            and p.value.id not in {"PRIVATE_COPY", "_PRIVATE_COPY"}
        ]
        return names[0] if len(names) == 1 else None
    return None


def is_routed(site: Site) -> bool:
    """A write onto a private file the rule can see, in one function body (plan 6.6)."""
    scope = site.scope_info.node if site.scope_info is not None else None
    if scope is None:
        return False
    if site.sink == COPY_SINK:
        name = _copy_path_name(site.node)
        sql = _sql_text(site.node.args[0], name or "") if site.node.args else None
        return (
            name is not None
            and sql is not None
            and _bound_once_by(scope, name, "precreate_private")
            and not _touches_path(scope, name)
            and _copy_options_ok(sql)
        )
    if site.sink not in HANDLE_WRITERS:
        return False
    index, keyword = HANDLE_WRITERS[site.sink]
    name = _name_arg(site.node, index, keyword)
    if name is None:
        return False
    if _bound_once_by(scope, name, "open_private"):
        return True
    return (
        site.sink in PATH_WRITERS
        and _bound_once_by(scope, name, "precreate_private")
        and not _touches_path(scope, name)
    )


def routed_keys(sites: Iterable[Site]) -> frozenset[Key]:
    return frozenset(s.key for s in sites if is_routed(s))


def disposition_findings(
    entries: list[dict[str, object]],
    sites: dict[Key, Site],
    kept: frozenset[str],
    routed: frozenset[Key] = frozenset(),
) -> list[Finding]:
    out: list[Finding] = []
    for entry in entries:
        sink = str(entry["sink"])
        if sink not in CREATING_SINKS:
            continue
        key: Key = (str(entry["module"]), str(entry["function"]), sink, int(entry["ordinal"]))  # type: ignore[call-overload]
        site = sites.get(key)
        line = site.line if site is not None else 0
        disposition = entry.get("disposition")
        if disposition not in DISPOSITIONS or (
            disposition == "read" and _read_is_false(site, sink)
        ):
            out.append(Finding(key[0], line, key[1], "P1"))
        elif disposition == "private" and registry_key(key) not in kept and key not in routed:
            out.append(Finding(key[0], line, key[1], "P2"))
    return out


# -- P3 and P4: mode changes ------------------------------------------------------------------


def _swallows(handler: ast.ExceptHandler) -> bool:
    quiet = all(
        isinstance(s, (ast.Pass, ast.Continue))
        or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and s.value.value is ...)
        for s in handler.body
    )
    if not quiet:
        return False
    if handler.type is None:
        return True
    types = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    names = {getattr(t, "id", None) or getattr(t, "attr", None) for t in types}
    return bool(names & SWALLOWED)


def _in_swallowing_try(site: Site) -> bool:
    """The call sits in the `try` body (not a handler) of a try with a swallowing handler."""
    scope = site.scope_info.node if site.scope_info is not None else None
    if scope is None:
        return False
    for node in ast.walk(scope):
        if isinstance(node, ast.Try) and any(_swallows(h) for h in node.handlers):
            if any(site.node is sub for stmt in node.body for sub in ast.walk(stmt)):
                return True
    return False


def _is_file_mode(node: ast.AST | None) -> bool:
    if node is None:
        return True
    try:
        value = ast.literal_eval(node)
    except ValueError:
        return True
    return not isinstance(value, int) or value & 0o111 == 0


def mode_findings(sites: list[Site], exempt_prefix: str) -> list[Finding]:
    out: list[Finding] = []
    for site in sites:
        if site.sink not in MODE_SINKS:
            continue
        if _in_swallowing_try(site):
            out.append(Finding(site.module, site.line, site.function, "P3"))
        if site.sink == "os.fchmod" or site.module.startswith(exempt_prefix):
            continue
        index = 0 if site.sink.startswith("Path.") else 1
        if _is_file_mode(_mode_arg(site.node, index)):
            out.append(Finding(site.module, site.line, site.function, "P4"))
    return out


# -- P5: a private open does not follow a final symlink ----------------------------------------


def _module_assigns(root: Path, module: str) -> dict[str, ast.expr]:
    tree = ast.parse((root / module).read_text(encoding="utf-8"))
    return {
        t.id: n.value
        for n in tree.body
        if isinstance(n, ast.Assign)
        for t in n.targets
        if isinstance(t, ast.Name)
    }


def _flags_of(
    expr: ast.AST,
    local: dict[str, ast.expr],
    module: dict[str, ast.expr],
    seen: frozenset[str] = frozenset(),
) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Attribute):
            names.add(_flag_name(sub))
        elif isinstance(sub, ast.Name) and sub.id not in FLAG_MODULES and sub.id not in seen:
            followed = local.get(sub.id) or module.get(sub.id)
            if followed is not None:
                names |= _flags_of(followed, {}, module, seen | {sub.id})
    return names


def private_open_findings(sites: list[Site], root: Path) -> list[Finding]:
    out: list[Finding] = []
    for site in sites:
        if site.sink != "os.open":
            continue
        shift = 1 if isinstance(site.node.func, ast.Name) and site.node.func.id == "_call" else 0
        flags = _mode_arg(site.node, 1 + shift, "flags")
        mode = _mode_arg(site.node, 2 + shift, "mode")
        if flags is None or not (isinstance(mode, ast.Constant) and mode.value == 0o600):
            continue
        local = site.scope_info.assigned if site.scope_info is not None else {}
        names = _flags_of(flags, local, _module_assigns(root, site.module))
        if "O_CREAT" in names and "O_NOFOLLOW" not in names:
            out.append(Finding(site.module, site.line, site.function, "P5"))
    return out


# -- the engine -------------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _engine_sites() -> tuple[Site, ...]:
    return tuple(scan_tree(SRC)[0])


EXPECTED_POOL = ("measure_pool_quality", "pyarrow.parquet.write_table", 0)
EXPECTED_RUN = ("BoundedExternalSorter._write_run", "pyarrow.ipc.new_file", 0)
EXPECTED_MERGE = ("BoundedExternalSorter._merge_group", "pyarrow.ipc.new_file", 0)
PQ_WRITER = "pyarrow.parquet.ParquetWriter"
NEW_STREAM = "pyarrow.ipc.new_stream"
EXECUTE = "duckdb.connection.execute"


def _kept() -> frozenset[str]:
    if not SINKS_JSON.is_file():
        return frozenset()  # test_private_baseline_has_no_stale_keys fails on the absence
    doc = json.loads(SINKS_JSON.read_text(encoding="utf-8"))
    assert doc["sentry_id"] == "private-file-sinks"
    return frozenset(doc["entries"])


def _engine_dispositions() -> list[Finding]:
    sites = {s.key: s for s in _engine_sites()}
    return disposition_findings(
        load_registry(REGISTRY), sites, _kept(), routed_keys(sites.values())
    )


def test_creating_rows_have_an_honest_disposition() -> None:
    found = [str(f) for f in _engine_dispositions() if f.rule == "P1"]
    assert not found, "add disposition = public | private | read:\n" + "\n".join(found)


def test_private_rows_go_through_write_private() -> None:
    found = [str(f) for f in _engine_dispositions() if f.rule == "P2"]
    assert not found, "write private files with fileaccess.write_private:\n" + "\n".join(found)


_OOC = "decoy_engine/execution/out_of_core/"
ROUTED_ROWS = (
    *(
        ("decoy_engine/declared_casting/_stream.py", "stage_typed_sources", PQ_WRITER, n)
        for n in (0, 1)
    ),
    ("decoy_engine/execution/native/_pool_quality.py", *EXPECTED_POOL),
    (f"{_OOC}_external_sort.py", *EXPECTED_RUN),
    (f"{_OOC}_external_sort.py", *EXPECTED_MERGE),
    *(
        (f"{_OOC}_payload_store.py", f"{c}", NEW_STREAM, 0)
        for c in (
            "SpillPayloadStore.append",
            "RawParentKeySpill.__init__",
            "SpillChildKeys.__init__",
        )
    ),
    *(
        (f"{_OOC}{m}.py", fn, EXECUTE, n)
        for m, fn in (("_multi_parent", "merge_parent_relations"), ("_relation", "_build_relation"))
        for n in range(3)
    ),
)
PRIMITIVE_ROWS = (
    (
        "decoy_engine/declared_casting/_quarantine_local.py",
        "LocalProtectedQuarantineSink._open_artifact",
        "os.open",
        0,
    ),
    (f"{_OOC}_scratch.py", "open_private", "os.open", 0),
    ("decoy_engine/fileaccess/_local.py", "LocalOutputTxn.create_file", "tempfile.mkstemp", 0),
)


def test_routed_rows_are_not_baselined() -> None:
    routed = routed_keys(_engine_sites())
    assert {registry_key(k) for k in routed} == {registry_key(k) for k in ROUTED_ROWS}
    held = sorted(_kept() & {registry_key(k) for k in routed})
    assert not held, "routed rows need no baseline entry (remove them):\n" + "\n".join(held)


def test_private_baseline_is_only_primitives() -> None:
    assert _kept() == {registry_key(k) for k in PRIMITIVE_ROWS}


def _copy_option_pairs(options: str) -> dict[str, str]:
    pairs = (item.split() for item in options.split(","))
    return {words[0].upper(): words[1].lower() for words in pairs}


def test_private_copy_options_are_in_place_writes() -> None:
    assert _copy_option_pairs(PRIVATE_COPY) == {"FORMAT": "parquet", "USE_TMP_FILE": "false"}


def test_private_baseline_has_no_stale_keys() -> None:
    assert SINKS_JSON.is_file(), "the private-file-sinks baseline is missing"
    private = {
        registry_key((str(e["module"]), str(e["function"]), str(e["sink"]), int(e["ordinal"])))  # type: ignore[call-overload]
        for e in load_registry(REGISTRY)
        if e.get("disposition") == "private"
    }
    stale = sorted(_kept() - private)
    assert not stale, "baseline keys that are no longer private rows (remove them):\n" + (
        "\n".join(stale)
    )


def test_private_opens_do_not_follow_a_final_symlink() -> None:
    found = [str(f) for f in private_open_findings(list(_engine_sites()), SRC)]
    assert not found, "a 0600 create without O_NOFOLLOW (P5):\n" + "\n".join(found)


@pytest.mark.parametrize("rule", ["P3", "P4"])
def test_no_swallowed_or_late_mode_change(rule: str) -> None:
    found = [str(f) for f in mode_findings(list(_engine_sites()), EXEMPT_PREFIX) if f.rule == rule]
    assert not found, "no swallowed chmod (P3); create 0600 with write_private (P4):\n" + (
        "\n".join(found)
    )


def test_walk_is_not_vacuous() -> None:
    creating = [e for e in load_registry(REGISTRY) if e["sink"] in CREATING_SINKS]
    assert len(creating) >= 30
    seen: dict[tuple[str, str], int] = {}
    for site in _engine_sites():
        if site.sink in MODE_SINKS:
            seen[(site.module, site.sink)] = seen.get((site.module, site.sink), 0) + 1
    known = {
        ("decoy_engine/execution/out_of_core/_scratch.py", "os.fchmod"): 1,
        ("decoy_engine/fileaccess/_protected_dir.py", "os.chmod"): 1,
        ("decoy_engine/declared_casting/_quarantine_local.py", "os.fchmod"): 1,
    }
    short = {k: (n, seen.get(k, 0)) for k, n in known.items() if seen.get(k, 0) < n}
    assert not short, f"the scan missed known mode-change sites: {short}"


# -- seeded corpus ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def seeded(tmp_path_factory: pytest.TempPathFactory) -> dict[str, set[str]]:
    root = tmp_path_factory.mktemp("private_files")
    package = root / "pf"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    for module in SEEDED.glob("*.py.txt"):
        shutil.copyfile(module, package / module.name.removesuffix(".txt"))
    sites = scan_tree(root, package="pf")[0]
    entries = load_registry(SEEDED / "seeded_registry.toml.txt")
    findings = disposition_findings(
        entries, {s.key: s for s in sites}, frozenset(), routed_keys(sites, root, SEEDED_NAMES)
    )
    findings += mode_findings(sites, "pf/fileaccess/")
    findings += private_open_findings(sites, root)
    out: dict[str, set[str]] = {}
    for f in findings:
        out.setdefault(f"{f.path}::{f.function}", set()).add(f.rule)
    return out


@pytest.mark.parametrize(
    ("case", "rules"),
    [
        ("pf/seeded_p1_p2.py::master_key", {"P1"}),
        ("pf/seeded_p1_p2.py::key_dir", {"P2"}),
        ("pf/seeded_read_row.py::save", {"P1"}),
        ("pf/seeded_read_row.py::wrapped_write", {"P1"}),
        ("pf/seeded_private_row.py::save", {"P2"}),
        ("pf/seeded_read_row.py::osflags_write", {"P1"}),
        ("pf/seeded_osflags.py::private_without_nofollow", {"P5"}),
        ("pf/seeded_osflags.py::private_os_spelling_without_nofollow", {"P5"}),
        ("pf/seeded_osflags.py::private_named_flags_without_nofollow", {"P5"}),
        ("pf/seeded_osflags.py::private_local_flags_without_nofollow", {"P5"}),
        ("pf/seeded_modes.py::swallowed_dir_chmod", {"P3"}),
        ("pf/seeded_modes.py::swallowed_fchmod", {"P3"}),
        ("pf/seeded_modes.py::from_import_alias", {"P4"}),
        ("pf/seeded_modes.py::module_alias_variable_mode", {"P4"}),
        ("pf/seeded_routed.py::reassigned_handle", {"P2"}),
        ("pf/seeded_routed.py::unlink_then_reopen", {"P2"}),
        ("pf/seeded_routed.py::_write", {"P2"}),
        ("pf/seeded_routed.py::aliased_handle", {"P2"}),
        ("pf/seeded_routed.py::plain_open_handle", {"P2"}),
        ("pf/seeded_routed.py::copy_option_omitted", {"P2"}),
        ("pf/seeded_routed.py::copy_option_true", {"P2"}),
        ("pf/seeded_routed.py::copy_option_dynamic", {"P2"}),
        ("pf/seeded_routed.py::copy_option_conflict", {"P2"}),
        ("pf/seeded_routed.py::rebound_far", {"P2"}),
        ("pf/seeded_routed.py::self_attribute_handle", {"P2"}),
        ("pf/seeded_routed.py::inline_precreate_param", {"P2"}),
        ("pf/seeded_routed.py::inline_precreate_sql", {"P2"}),
        ("pf/seeded_routed.py::copy_literal_target", {"P2"}),
        ("pf/seeded_routed.py::copy_reads_param_and_target", {"P2"}),
        ("pf/seeded_routed.py::two_copies_one_execute", {"P2"}),
        ("pf/seeded_routed.py::unlink_between", {"P2"}),
        ("pf/seeded_routed.py::foreign_open_private", {"P2"}),
        ("pf/seeded_routed.py::nested_def_binding", {"P2"}),
        ("pf/seeded_routed.py::with_writer_not_first", {"P2"}),
        ("pf/seeded_shadowed.py::shadowed_helper", {"P2"}),
        ("pf/seeded_shadowed.py::local_copy_options", {"P2"}),
    ],
)
def test_seeded_case_is_caught_by_its_rule(
    seeded: dict[str, set[str]], case: str, rules: set[str]
) -> None:
    assert seeded.get(case) == rules


def test_seeded_controls_pass(seeded: dict[str, set[str]]) -> None:
    assert "pf/seeded_modes.py::directory_chmod_and_fchmod" not in seeded
    assert "pf/seeded_p1_p2.py::public_report" not in seeded
    assert "pf/seeded_read_row.py::wrapped_read" not in seeded
    assert "pf/seeded_read_row.py::osflags_read" not in seeded
    assert "pf/seeded_osflags.py::private_with_nofollow" not in seeded
    assert "pf/seeded_osflags.py::public_create" not in seeded
    assert "pf/seeded_routed.py::routed_with" not in seeded
    assert "pf/seeded_routed.py::routed_assign" not in seeded
    assert "pf/seeded_routed.py::routed_copy" not in seeded
    assert "pf/seeded_routed.py::routed_attr_target" not in seeded
    assert "pf/seeded_routed.py::routed_copy_triple" not in seeded
