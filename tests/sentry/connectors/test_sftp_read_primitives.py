"""F25 G7-2 case 13: no unbounded paramiko read primitive in the SFTP connector.

`prefetch`, `readv`, `getfo` and `get` send a READ for the whole span and buffer the replies, and
`SFTPClient.open` is the spelling the outbound sentry reads as a GCS call. A read goes through
`iter_sftp_file`, which asks for at most 1 MiB. This sentry parses the two SFTP modules and flags
those names on an SFTP receiver, plus `.read()` and `.read(-1)`, plus a read-mode `.file(` call
outside `(connectors/_sftp_client.py, iter_sftp_file)`.

An SFTP receiver is a name bound in the same function from `open_sftp()`, `.file(...)`,
`.open(...)` or `self._connect()` (including `with ... as`, walrus and the second item of a tuple
from `_open_sftp(...)`), the attribute `self._sftp`, or a parameter named `sftp` or `fp`. A call
that takes `receiver.file` or `receiver.open` as an argument (the `_call(classify, sftp.file, ...)`
shape) binds its result the same way. Only attributes of those receivers are checked, so
`os.environ.get` or `sys.modules.get` are out of scope by construction.

Covered: attribute calls and references, chained calls on a receiver, `getattr(receiver, "<lit>")`.
Not covered (V2-LOG): names built at run time.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCANNED = [
    "src/decoy_engine/connectors/sftp.py",
    "src/decoy_engine/connectors/_sftp_client.py",
]
READ_OPEN_SCOPE = {("src/decoy_engine/connectors/_sftp_client.py", "iter_sftp_file")}
BANNED_ATTRS = {"prefetch", "readv", "getfo", "get", "open"}
PARAM_NAMES = {"sftp", "fp"}
OPEN_CALLS = {"open_sftp", "_open_sftp"}


def _attr_is(node: ast.AST, *names: str) -> bool:
    return isinstance(node, ast.Attribute) and node.attr in names


def _is_self_sftp(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "_sftp"
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    )


def _binds_receiver(value: ast.AST, names: set[str]) -> bool:
    """Whether `value` is an expression whose result is an SFTP receiver."""
    if not isinstance(value, ast.Call):
        return _is_receiver(value, names)
    func = value.func
    if _attr_is(func, "file", "open", "open_sftp", "_connect"):
        return True
    if isinstance(func, ast.Name) and func.id in OPEN_CALLS:
        return True
    taken = [*value.args, *(k.value for k in value.keywords)]
    return any(_attr_is(a, "file", "open") and _is_receiver(a.value, names) for a in taken)


def _is_receiver(node: ast.AST, names: set[str]) -> bool:
    if isinstance(node, ast.Name):
        return node.id in names
    if _is_self_sftp(node):
        return True
    return isinstance(node, ast.Call) and _binds_receiver(node, names)


def _receivers(func: ast.AST) -> set[str]:
    names: set[str] = set()
    if isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef):
        args = [*func.args.posonlyargs, *func.args.args, *func.args.kwonlyargs]
        names |= {a.arg for a in args if a.arg in PARAM_NAMES}
    for _ in range(3):  # a few passes so a binding from an earlier binding is found
        for node in ast.walk(func):
            if isinstance(node, ast.Assign):
                _bind_assign(node, names)
            elif isinstance(node, ast.With | ast.AsyncWith):
                for item in node.items:
                    if isinstance(item.optional_vars, ast.Name) and _binds_receiver(
                        item.context_expr, names
                    ):
                        names.add(item.optional_vars.id)
            elif isinstance(node, ast.NamedExpr) and _binds_receiver(node.value, names):
                names.add(node.target.id)
    return names


def _bind_assign(node: ast.Assign, names: set[str]) -> None:
    if not _binds_receiver(node.value, names):
        return
    for target in node.targets:
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, ast.Tuple):
            call = node.value
            from_open = (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id in OPEN_CALLS
            )
            if from_open and len(target.elts) > 1 and isinstance(target.elts[1], ast.Name):
                names.add(target.elts[1].id)  # the second item; the first is the SSH client


def _write_mode(call: ast.Call, node: ast.Attribute) -> bool:
    """Whether `.file` is opened for writing: `sftp.file(p, "wb")`, or the attribute passed on as
    `_call(classify, sftp.file, p, "wb")`, where the mode is two arguments after it."""
    keywords = {k.arg: k.value for k in call.keywords}
    mode: ast.AST | None = keywords.get("mode")
    if mode is None:
        idx = 1 if call.func is node else (call.args.index(node) + 2 if node in call.args else -1)
        mode = call.args[idx] if 0 <= idx < len(call.args) else None
    return (
        isinstance(mode, ast.Constant)
        and isinstance(mode.value, str)
        and bool(set(mode.value) & set("wax"))
    )


def scan_source(source: str, path: str) -> list[str]:
    """Findings for one module's source: `path:function:line: what`."""
    tree = ast.parse(source)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    out: list[str] = []
    scopes: list[ast.AST] = [
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
    ]
    scopes.append(tree)
    for scope in scopes:
        names = _receivers(scope)
        fname = getattr(scope, "name", "<module>")
        for node in ast.walk(scope):
            what = _finding(node, names, parents, (path, fname))
            if what:
                out.append(f"{path}:{fname}:{node.lineno}: {what}")
    return sorted(set(out))


def _finding(node: ast.AST, names: set[str], parents: dict, where: tuple[str, str]) -> str | None:
    if isinstance(node, ast.Attribute) and _is_receiver(node.value, names):
        if node.attr in BANNED_ATTRS:
            return f"`.{node.attr}` on an SFTP receiver"
        if node.attr == "file":
            parent = parents.get(node)
            write = isinstance(parent, ast.Call) and _write_mode(parent, node)
            if not write and where not in READ_OPEN_SCOPE:
                return "read-mode `.file` outside iter_sftp_file"
        return None
    if isinstance(node, ast.Call):
        func = node.func
        if _attr_is(func, "read") and _is_receiver(func.value, names):
            bare = not node.args and not node.keywords
            neg = (
                len(node.args) == 1
                and isinstance(node.args[0], ast.UnaryOp)
                and isinstance(node.args[0].op, ast.USub)
            )
            if bare or neg:
                return "unbounded `.read()`"
        if (
            isinstance(func, ast.Name)
            and func.id == "getattr"
            and len(node.args) >= 2
            and _is_receiver(node.args[0], names)
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value in BANNED_ATTRS
        ):
            return "`getattr` of a banned name on an SFTP receiver"
    return None


@pytest.mark.parametrize("rel", SCANNED)
def test_real_tree_has_no_unbounded_read_primitive(rel: str) -> None:
    assert scan_source((ROOT / rel).read_text(), rel) == []


POSITIVE = {
    "with_as": "def f(sftp, p):\n    with sftp.file(p, 'rb') as handle:\n        handle.prefetch()\n",
    "tuple": "def f(c):\n    client, remote = _open_sftp(c)\n    remote.get('a', 'b')\n",
    "walrus": "def f(self):\n    if (remote := self._connect()):\n        remote.get('a')\n",
    "readv": "def f(fp):\n    fp.readv([(0, 1)])\n",
    "getfo": "def f(sftp):\n    sftp.getfo('a', None)\n",
    "open": "def f(sftp):\n    sftp.open('a', 'rb')\n",
    "read_all": "def f(fp):\n    return fp.read()\n",
    "read_neg": "def f(fp):\n    return fp.read(-1)\n",
    "chained": "def f(sftp):\n    sftp.file('a', 'rb').prefetch()\n",
    "getattr": "def f(sftp):\n    return getattr(sftp, 'prefetch')\n",
    "self_sftp": "def f(self):\n    self._sftp.get('a', 'b')\n",
    "reference": "def f(fp):\n    return _call(c, fp.prefetch)\n",
    "bound_by_call": "def f(sftp):\n    fp = _call(c, sftp.file, 'a', 'rb')\n    fp.prefetch()\n",
    "read_file_ref": "def f(sftp):\n    return _call(c, sftp.file, 'a', 'rb')\n",
    "read_file_elsewhere": "def f(sftp):\n    return sftp.file('a', 'rb')\n",
}
NEGATIVE = """
import os, sys
def f(fp, sftp, self):
    os.environ.get('X')
    sys.modules.get('paramiko')
    d = {}
    d.get('k')
    fp.read(10)
    sftp.file('out', 'wb')
    sftp.listdir_attr('.')
    self._sftp.stat('.')
def g(c):
    client, remote = _open_sftp(c)
    client.get_transport()
"""


@pytest.mark.parametrize("name", POSITIVE)
def test_seeded_forms_are_flagged(name: str) -> None:
    assert scan_source(POSITIVE[name], "scratch.py"), name


def test_seeded_negative_case_is_clean() -> None:
    assert scan_source(NEGATIVE, "scratch.py") == []


def test_prefetch_in_iter_sftp_file_is_flagged() -> None:
    rel = "src/decoy_engine/connectors/_sftp_client.py"
    source = (ROOT / rel).read_text()
    marker = "    try:\n"
    assert marker in source
    mutated = source.replace(marker, "    try:\n        fp.prefetch()\n", 1)
    assert scan_source(mutated, rel)
