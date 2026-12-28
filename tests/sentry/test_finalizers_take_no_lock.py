"""Sentry: no finalizer in the engine waits for a lock.

Garbage collection can run a finalizer inside a `with lock:` block of its own thread, and the process
then hangs. State that a finalizer changes goes through `decoy_engine._inbox.Inbox`: `post` never
waits. An `RLock` does not hang, but it lets the finalizer in the middle of the holder's change.

The roots are the callback of each `weakref.finalize`, each `__del__`, and the cleanup of each
generator (`finally`, and a handler that catches `GeneratorExit`): the collector closes a dropped one.
From there the scan follows calls to functions it can name: in the module, imported from the engine, or
`self.x()` of the same class, bound callbacks (`self._held.close`) excepted.

Limit: a call on any other object (`sink.on_event`) is not followed. Those are covered by
`tests/unit/test_finalizers_never_wait.py`. An `atexit` handler is no root: it runs on the main thread
after its code has ended, so that thread holds no lock.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
_LOCKS = {"Lock", "RLock", "Condition", "Semaphore", "BoundedSemaphore"}
_CAUGHT_AT_CLOSE = {"BaseException", "GeneratorExit"}
_Function = ast.FunctionDef | ast.AsyncFunctionDef
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
Key = tuple[str, str]  # module, qualified name


def _last(node: ast.AST) -> str:
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def _own(body: list[ast.stmt]) -> Iterator[ast.AST]:
    """The nodes of a body, without those of functions and classes defined in it."""
    waiting: list[ast.AST] = list(body)
    while waiting:
        node = waiting.pop()
        yield node
        if not isinstance(node, _SCOPES):
            waiting += ast.iter_child_nodes(node)


@dataclass
class _Module:
    """One module: its functions, the names it imports, and the names it binds to a lock."""

    name: str
    tree: ast.Module
    functions: dict[str, _Function] = field(default_factory=dict)
    imports: dict[str, Key] = field(default_factory=dict)
    locks: set[str] = field(default_factory=set)
    inboxes: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        for node in self.tree.body:
            if isinstance(node, _Function):
                self.functions[node.name] = node
            elif isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, _Function):
                        self.functions[f"{node.name}.{item.name}"] = item
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ImportFrom) and node.module and not node.level:
                for alias in node.names:
                    self.imports[alias.asname or alias.name] = (node.module, alias.name)
            targets, value = _assigned(node)
            if isinstance(value, ast.Call) and _last(value.func) in _LOCKS:
                self.locks |= {_last(target) for target in targets}
            if isinstance(value, ast.Call) and _last(value.func) == "Inbox":
                self.inboxes |= {_last(target) for target in targets}


def _assigned(node: ast.AST) -> tuple[list[ast.expr], ast.expr | None]:
    if isinstance(node, ast.Assign):
        return node.targets, node.value
    return ([node.target], node.value) if isinstance(node, ast.AnnAssign) else ([], None)


def _close_cleanup(function: _Function) -> list[ast.stmt]:
    """What runs when the collector closes a generator that is suspended at a `yield`."""
    found: list[ast.stmt] = []
    for node in _own(function.body):
        if not isinstance(node, ast.Try):
            continue
        if any(isinstance(n, ast.Yield | ast.YieldFrom) for n in _own(node.body)):
            found += node.finalbody
            for handler in node.handlers:
                caught = handler.type
                names = caught.elts if isinstance(caught, ast.Tuple) else [caught]
                if any(n is None or _last(n) in _CAUGHT_AT_CLOSE for n in names):
                    found += handler.body
    return found


def _roots(module: _Module) -> Iterator[tuple[str, str, list[ast.stmt]]]:
    """`(label, class, statements)` of everything the collector can run."""
    for name, function in module.functions.items():
        owner = name.rpartition(".")[0]
        if function.name == "__del__":
            yield name, owner, function.body
        if cleanup := _close_cleanup(function):
            yield f"{name} (closed)", owner, cleanup
        for node in _own(function.body):
            if isinstance(node, ast.Call) and _last(node.func) == "finalize" and len(node.args) > 1:
                yield f"{name} (finalize)", owner, _as_calls(node.args[1:], function)


def _as_calls(given: list[ast.expr], function: _Function) -> list[ast.stmt]:
    """The callback of a `finalize`, and each argument, as if called. For `*cleanup`, every name in
    the values that `function` assigns to `cleanup`."""
    called: list[ast.expr] = []
    for arg in given:
        if not isinstance(arg, ast.Starred):
            called.append(arg)
            continue
        for node in _own(function.body):
            targets, value = _assigned(node)
            if value is not None and any(_last(t) == _last(arg.value) for t in targets):
                called += [n for n in ast.walk(value) if isinstance(n, ast.Name)]
    return [ast.Expr(ast.Call(func=target, args=[], keywords=[])) for target in called]


def _waits(node: ast.AST, module: _Module) -> str | None:
    """The lock that `node` waits for, if any."""
    if isinstance(node, ast.With):
        for item in node.items:
            if _last(item.context_expr) in module.locks | module.inboxes:
                return _last(item.context_expr)
    if isinstance(node, ast.Call) and _last(node.func) == "acquire":
        blocking = next((k.value for k in node.keywords if k.arg == "blocking"), None)
        if not (isinstance(blocking, ast.Constant) and blocking.value is False):
            return "acquire"
    return None


def _called(node: ast.AST, module: _Module, owner: str) -> Key | None:
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if isinstance(func, ast.Name):
        if func.id in module.functions:
            return module.name, func.id
        return module.imports.get(func.id)
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        if func.value.id == "self" and f"{owner}.{func.attr}" in module.functions:
            return module.name, f"{owner}.{func.attr}"
    return None


def findings(sources: dict[str, str]) -> list[str]:
    """`module: root -> function waits for lock` for each lock a finalizer can wait for."""
    modules = {name: _Module(name, ast.parse(text)) for name, text in sources.items()}
    found: set[str] = set()
    for module in modules.values():
        for label, root_owner, body in _roots(module):
            seen: set[Key] = set()
            waiting = [(module, root_owner, label, body)]
            while waiting:
                here, owner, name, statements = waiting.pop()
                for node in _own(statements):
                    lock = _waits(node, here)
                    if lock is not None:
                        found.add(f"{module.name}: {label} -> {here.name}.{name} waits for {lock}")
                    key = _called(node, here, owner)
                    if key is None or key in seen or key[0] not in modules:
                        continue
                    seen.add(key)
                    target = modules[key[0]].functions.get(key[1])
                    if target is not None:
                        parent = key[1].rpartition(".")[0]
                        waiting.append((modules[key[0]], parent, key[1], target.body))
    return sorted(found)


def _engine() -> dict[str, str]:
    found = {}
    for path in sorted(SRC.rglob("*.py")):
        parts = path.relative_to(SRC).with_suffix("").parts
        found[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path.read_text("utf-8")
    return found


def test_no_finalizer_of_the_engine_waits_for_a_lock() -> None:
    assert findings(_engine()) == []


def test_the_scan_reaches_the_finalizers_of_the_engine() -> None:
    """If a finalizer is renamed or moved, the scan must not go quiet."""
    modules = [_Module(name, ast.parse(text)) for name, text in _engine().items()]
    labels = {f"{m.name}:{label}" for m in modules for label, _, _ in _roots(m)}
    assert {
        "decoy_engine.fileaccess._scratch:ScratchArena.__init__ (finalize)",
        "decoy_engine.fileaccess._output:RootedOutputTxn.__init__ (finalize)",
        "decoy_engine.fileaccess._entry:_BoundIterator.__del__",
        "decoy_engine.progress:ProgressChannel.count_rows (closed)",
        "decoy_engine.progress:ProgressChannel.phase (closed)",
    } <= labels


_HEAD = "import threading, weakref\n_LOCK = threading.Lock()\n"
_TAKES = "def forget():\n    with _LOCK:\n        pass\n"


def _scan(body: str, **more: str) -> list[str]:
    return findings({"m": _HEAD + body, **more})


def test_each_kind_of_finalizer_is_followed() -> None:
    cases = [
        "class A:\n    def __init__(self):\n        weakref.finalize(self, forget)\n",
        "class A:\n    def __del__(self):\n        forget()\n",
        "class A:\n    def __del__(self):\n        self.end()\n    def end(self):\n        forget()\n",
        "def g():\n    try:\n        yield\n    finally:\n        forget()\n",
        "def g():\n    try:\n        yield\n    except BaseException:\n        forget()\n",
        "class A:\n    def __del__(self):\n        _LOCK.acquire()\n",
    ]
    for case in cases:
        assert len(_scan(_TAKES + case)) == 1, case
    moved = "from n import forget\nclass A:\n    def __del__(self):\n        forget()\n"
    assert _scan(moved, n=_HEAD + _TAKES) == ["m: A.__del__ -> n.forget waits for _LOCK"]


def test_what_cannot_hang_is_no_finding() -> None:
    cases = [
        "class A:\n    def __del__(self):\n        _LOCK.acquire(blocking=False)\n",
        "class A:\n    def close(self):\n        forget()\n",
        "def g():\n    try:\n        yield\n    except ValueError:\n        forget()\n",
        "def g():\n    try:\n        pass\n    finally:\n        forget()\n    yield\n",
        "BOX = Inbox(print)\nclass A:\n    def __del__(self):\n        BOX.post(1)\n",
    ]
    for case in cases:
        assert _scan(_TAKES + case) == [], case
    entered = "BOX = Inbox(print)\nclass A:\n    def __del__(self):\n        with BOX:\n            pass\n"
    assert len(_scan(entered)) == 1
