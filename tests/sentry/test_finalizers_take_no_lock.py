"""Sentry: no finalizer in the engine waits for a lock.

Garbage collection can run a finalizer inside a `with lock:` block of its own thread. With a plain
lock the process then hangs. Best is no lock: single steps such as `set.discard`. An `RLock` is
allowed, but two of them are not enough: a finalizer runs on any thread, so two threads can each hold
one and wait for the other. The engine's sinks share `SINK_LOCK` for that reason, and the second test
below keeps it at that one.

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
_LOCKS = {"Lock", "Condition", "Semaphore", "BoundedSemaphore"}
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
    """One module: its functions, the names it imports, and the names it binds to a lock, each with
    whether the lock is reentrant."""

    name: str
    tree: ast.Module
    functions: dict[str, _Function] = field(default_factory=dict)
    imports: dict[str, Key] = field(default_factory=dict)
    locks: dict[str, bool] = field(default_factory=dict)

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
            if isinstance(value, ast.Call) and _last(value.func) in (*_LOCKS, "RLock"):
                reentrant = _last(value.func) == "RLock"
                self.locks |= {_last(target): reentrant for target in targets}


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


def _waits(node: ast.AST, module: _Module, modules: dict[str, _Module]) -> tuple[str, bool] | None:
    """The lock that `node` waits for, with whether it is reentrant."""
    if isinstance(node, ast.With):
        for item in node.items:
            name = _last(item.context_expr)
            home, original = module.imports.get(name, (module.name, name))
            if home in modules and original in modules[home].locks:
                return f"{home}.{original}", modules[home].locks[original]
    if isinstance(node, ast.Call) and _last(node.func) == "acquire":
        blocking = next((k.value for k in node.keywords if k.arg == "blocking"), None)
        if not (isinstance(blocking, ast.Constant) and blocking.value is False):
            return "acquire", False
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
    """`module: root -> function waits for lock` for each plain lock a finalizer can wait for."""
    return sorted(line for line, reentrant in reached(sources).items() if not reentrant)


def reached(sources: dict[str, str]) -> dict[str, bool]:
    """Every lock that a finalizer can wait for, with whether it is reentrant."""
    modules = {name: _Module(name, ast.parse(text)) for name, text in sources.items()}
    found: dict[str, bool] = {}
    for module in modules.values():
        for label, root_owner, body in _roots(module):
            seen: set[Key] = set()
            waiting = [(module, root_owner, label, body)]
            while waiting:
                here, owner, name, statements = waiting.pop()
                for node in _own(statements):
                    lock = _waits(node, here, modules)
                    if lock is not None:
                        line = f"{module.name}: {label} -> {here.name}.{name} waits for {lock[0]}"
                        found[line] = lock[1]
                    key = _called(node, here, owner)
                    if key is None or key in seen or key[0] not in modules:
                        continue
                    seen.add(key)
                    target = modules[key[0]].functions.get(key[1])
                    if target is not None:
                        parent = key[1].rpartition(".")[0]
                        waiting.append((modules[key[0]], parent, key[1], target.body))
    return found


def _engine() -> dict[str, str]:
    found = {}
    for path in sorted(SRC.rglob("*.py")):
        parts = path.relative_to(SRC).with_suffix("").parts
        found[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path.read_text("utf-8")
    return found


def test_no_finalizer_of_the_engine_waits_for_a_lock() -> None:
    assert findings(_engine()) == []


def test_the_sinks_share_one_lock() -> None:
    """`SINK_LOCK` is reached through a sink, a call that the scan does not follow. A second reentrant
    lock would need an order between the two, and no finalizer keeps one."""
    sources = _engine()
    assert reached(sources) == {}
    users = [name for name, text in sources.items() if "SINK_LOCK" in text]
    assert users == [
        "decoy_engine._progress_events",
        "decoy_engine.run_result._collect",
        "decoy_engine.telemetry._recorder",
    ]
    for name in users[1:]:
        assert not _Module(name, ast.parse(sources[name])).locks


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
    assert _scan(moved, n=_HEAD + _TAKES) == ["m: A.__del__ -> n.forget waits for n._LOCK"]


def test_what_cannot_hang_is_no_finding() -> None:
    cases = [
        "class A:\n    def __del__(self):\n        _LOCK.acquire(blocking=False)\n",
        "class A:\n    def close(self):\n        forget()\n",
        "def g():\n    try:\n        yield\n    except ValueError:\n        forget()\n",
        "def g():\n    try:\n        pass\n    finally:\n        forget()\n    yield\n",
        "_R = threading.RLock()\nclass A:\n    def __del__(self):\n        with _R:\n            pass\n",
    ]
    for case in cases:
        assert _scan(_TAKES + case) == [], case


def test_an_imported_lock_is_followed() -> None:
    body = "from n import _LOCK as held\nclass A:\n    def __del__(self):\n        with held:\n            pass\n"
    assert _scan(body, n=_HEAD) == ["m: A.__del__ -> m.A.__del__ waits for n._LOCK"]
