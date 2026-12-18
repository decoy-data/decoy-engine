"""External source scan for the root-surface exclusions (24zj W0e).

The closure registry says which engine types stay off the root. This scanner reads the CLI and
platform source and reports a consumer of such a type, and a category that does not match the
type's role. It reads source with `ast`; it never imports or runs the scanned trees.

Gate step (not CI):
`python -m tests.sentry.release._surface_scan --cli <CLI tree> --platform <platform tree>`
"""

from __future__ import annotations

import ast
import dataclasses
import enum
import functools
import importlib
import inspect
import re
import sys
import types
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, NamedTuple

from pydantic import BaseModel

from tests.sentry.release import _root_surface as rs
from tests.sentry.release import _type_closure as tc

_ROOT = "decoy_engine"
SUBTREES = {"cli": "src", "platform": "api"}
_DOTTED = re.compile(rf"{_ROOT}(?:\.[A-Za-z_]\w*)+")
# Protocol slots whose annotation names one protocol but whose callers may supply a second.
EXTRA_SLOT_PROTOCOLS = {
    ("decoy_engine.context.ExecutionContext", "logger"): ("decoy_engine.context.StructuredEvents",)
}
# (defining-module prefix, role or None for any, category): the first match wins.
CATEGORY_RULES: tuple[tuple[str, str | None, str], ...] = (
    ("decoy_engine.config", "pydantic", "config-model"),
    ("decoy_engine.contracts.declared_casting", "pydantic", "config-model"),
    ("decoy_engine.contracts.column_shape", None, "column-shape"),
    ("decoy_engine.contracts.strategy_requirements", None, "strategy-metadata"),
    ("decoy_engine.execution._adapter", None, "strategy-metadata"),
    ("decoy_engine.execution._throughput_calibration", None, "estimate-band"),
    ("decoy_engine.execution._transactional_sink", "protocol", "engine-sink"),
    ("decoy_engine.execution._row_errors", None, "execution-result"),
    ("decoy_engine.execution._transforms", "exception", "execution-result"),
    ("decoy_engine.execution.native", None, "native-route"),
    ("decoy_engine.execution._operator_registry", None, "native-route"),
    ("decoy_engine.execution.pipeline._route_summary", None, "route-summary"),
    ("decoy_engine.execution.pipeline._route_plan", None, "route-summary"),
    ("decoy_engine.fileaccess", None, "access-capability"),
    ("decoy_engine.publication", None, "commit-receipt"),
    ("decoy_engine.plan", "dataclass", "compiled-plan"),
    ("decoy_engine.generation.composite", None, "composite-generation"),
    ("decoy_engine.generation.pool", None, "pool-cache"),
    ("decoy_engine.run_result", None, "contract-run-result"),
    ("decoy_engine.profiling._scan_core", "pydantic", "contract-scan"),
    ("decoy_engine.profiling._scan_integrity", "dataclass", "scan-integrity"),
    ("decoy_engine.profiling.model_pack", "dataclass", "detector-pack"),
    ("decoy_engine.profiling.types", "dataclass", "profile-statistic"),
    ("decoy_engine.profile._declared_columns", "dataclass", "declaration-input"),
    ("decoy_engine.profile._readers", None, "lazy-reader"),
    ("decoy_engine.profile._types", None, "profile-model"),
    ("decoy_engine.detection.ner", "enum", "detector-mode"),
    ("decoy_engine.detection.types", "dataclass", "detector-result"),
    ("decoy_engine.instrumentation", "dataclass", "execution-timing"),
    ("decoy_engine.verification.postmask", "dataclass", "post-scan-verdict"),
    ("decoy_engine._progress_events", None, "progress-event-base"),
    ("decoy_engine._value_free", "pydantic", "validation-base"),
    ("decoy_engine.reasons", None, "reason-record"),
    ("decoy_engine.subset", None, "subset-input"),
    ("decoy_engine.vault", "dataclass", "vault-commit"),
    ("decoy_engine.secret_providers", None, "vault-secret"),
)


class ScanInputError(Exception):
    """The tree to scan is missing or holds no production source."""


class Use(NamedTuple):
    repo: str
    path: str
    line: int
    target_qualname: str
    form: str


def role_of(obj: type) -> str:
    if issubclass(obj, BaseModel):
        return "pydantic"
    if issubclass(obj, enum.Enum):
        return "enum"
    if issubclass(obj, BaseException):
        return "exception"
    if getattr(obj, "_is_protocol", False):
        return "protocol"
    return "dataclass" if dataclasses.is_dataclass(obj) else "class"


def category_of(qualname: str, obj: object) -> str:
    """The category the closed rules give an engine type; `unknown` when no rule matches."""
    module = str(getattr(obj, "__module__", None) or qualname.rpartition(".")[0])
    role = role_of(obj) if inspect.isclass(obj) else "function"
    for prefix, rule_role, category in CATEGORY_RULES:
        if (module == prefix or module.startswith(prefix + ".")) and rule_role in (None, role):
            return category
    return "unknown"


def check(
    exclusions: Mapping[str, str], uses: Iterable[Use], objects: Mapping[str, object]
) -> list[str]:
    """Findings for exclusion rows (qualified name to category) against scan uses."""
    out: list[str] = []
    for name, category in sorted(exclusions.items()):
        if category not in rs.EXCLUSION_CATEGORIES:
            out.append(f"{name}: category {category!r} is not in EXCLUSION_CATEGORIES")
        elif name not in objects:
            out.append(f"{name}: no engine object to derive a category from")
        elif (derived := category_of(name, objects[name])) != category:
            out.append(f"{name}: category {category!r} but its role and module give {derived!r}")
    out += [
        f"{u.repo}:{u.path}:{u.line} uses excluded type {u.target_qualname} ({u.form}); "
        "export it from the root or give it a consumer row"
        for u in uses
        if u.target_qualname in exclusions
    ]
    return out


def _is_engine(name: str) -> bool:
    return name == _ROOT or name.startswith(_ROOT + ".")


def _is_def(obj: object) -> bool:
    return (inspect.isclass(obj) or inspect.isfunction(obj)) and _is_engine(
        str(getattr(obj, "__module__", ""))
    )


def _module(name: str) -> types.ModuleType | None:
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


def _attr(base: object, name: str) -> object:
    return getattr(base, name, None) if isinstance(base, (types.ModuleType, type)) else None


def _bind(env: dict[str, object], stmt: ast.stmt) -> None:
    """Add what an import statement binds to the name environment."""
    if isinstance(stmt, ast.Import):
        for alias in stmt.names:
            if _is_engine(alias.name):
                env[alias.asname or alias.name.split(".")[0]] = _module(
                    alias.name if alias.asname else _ROOT
                )
            elif alias.name == "importlib":
                env[alias.asname or alias.name] = importlib
    elif isinstance(stmt, ast.ImportFrom) and stmt.level == 0 and stmt.module:
        if stmt.module == "importlib":
            env.update({a.asname or a.name: _attr(importlib, a.name) for a in stmt.names})
        elif _is_engine(stmt.module):
            home = _module(stmt.module)
            for alias in stmt.names:
                obj = _attr(home, alias.name) or _module(f"{stmt.module}.{alias.name}")
                env[alias.asname or alias.name] = obj


class _FileScan:
    def __init__(self, repo: str, rel: str, tree: ast.Module) -> None:
        self.repo, self.rel, self.tree = repo, rel, tree
        self.env: dict[str, object] = {}
        self.classes = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
        self.instances: dict[str, str] = {}
        self.uses: set[Use] = set()

    def resolve(self, node: ast.expr) -> object:
        if isinstance(node, ast.Name):
            return self.env.get(node.id)
        if isinstance(node, ast.Attribute):
            return _attr(self.resolve(node.value), node.attr)
        if isinstance(node, ast.Call) and self.resolve(node.func) is importlib.import_module:
            arg = node.args[0] if node.args else None
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                return _module(arg.value) if _is_engine(arg.value) else None
        return None

    def note(self, node: ast.AST, obj: object, form: str) -> None:
        if _is_def(obj):
            line = getattr(node, "lineno", 0)
            self.uses.add(Use(self.repo, self.rel, line, tc.qualified(obj), form))

    def run(self) -> None:
        stmts = sorted(
            (
                n
                for n in ast.walk(self.tree)
                if isinstance(n, (ast.Import, ast.ImportFrom, ast.Assign))
            ),
            key=lambda n: (n.lineno, n.col_offset),
        )
        for stmt in stmts:
            _bind(self.env, stmt)
            if isinstance(stmt, ast.ImportFrom):
                for alias in stmt.names:
                    self.note(stmt, self.env.get(alias.asname or alias.name), "from")
            elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                self.assign(stmt.targets[0], stmt.value)
        for node in ast.walk(self.tree):
            self.visit(node)

    def assign(self, target: ast.expr, value: ast.expr) -> None:
        if not isinstance(target, ast.Name):
            return
        self.env[target.id] = self.resolve(value)
        if (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id in self.classes
        ):
            self.instances[target.id] = value.func.id

    def visit(self, node: ast.AST) -> None:
        if isinstance(node, ast.Attribute):
            if isinstance(self.resolve(node.value), types.ModuleType):
                self.note(node, self.resolve(node), "import")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _DOTTED.fullmatch(node.value):
                home, _, name = node.value.rpartition(".")
                self.note(node, _attr(_module(home), name), "literal")
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in ("getattr", "hasattr"):
                key = node.args[1] if len(node.args) > 1 else None
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    self.note(node, _attr(self.resolve(node.args[0]), key.value), "getattr")
            self.visit_slots(node)

    def slot_class(self, value: ast.expr) -> ast.ClassDef | None:
        """The scanned class a slot value stands for: `C`, `C()` or a name bound to `C()`."""
        if isinstance(value, ast.Call):
            value = value.func
        if not isinstance(value, ast.Name):
            return None
        return self.classes.get(self.instances.get(value.id, value.id))

    def visit_slots(self, call: ast.Call) -> None:
        callee = self.resolve(call.func)
        if not _is_def(callee):
            return
        for kw in call.keywords:
            klass = self.slot_class(kw.value) if kw.arg else None
            if klass is None or kw.arg is None:
                continue
            for proto in _slot_protocols(callee, kw.arg):
                if _matches(klass, proto, self.classes):
                    line = kw.value.lineno
                    self.uses.add(Use(self.repo, self.rel, line, tc.qualified(proto), "protocol"))


@functools.cache
def _slot_protocols(callee: Any, arg: str) -> tuple[type, ...]:
    target = callee.__init__ if inspect.isclass(callee) else callee
    annotation = getattr(target, "__annotations__", {}).get(arg)
    found: list[object] = []
    if annotation is not None:
        try:
            found = tc.annotation_refs(annotation, tc.namespace_of(callee.__module__), arg)
        except tc.ClosureError:
            found = []
    for dotted in EXTRA_SLOT_PROTOCOLS.get((tc.qualified(callee), arg), ()):
        home, _, name = dotted.rpartition(".")
        found.append(getattr(importlib.import_module(home), name))
    return tuple(
        o for o in found if inspect.isclass(o) and getattr(o, "_is_protocol", False) and _is_def(o)
    )


def _members(klass: ast.ClassDef, classes: Mapping[str, ast.ClassDef]) -> dict[str, ast.AST]:
    out: dict[str, ast.AST] = {}
    for base in klass.bases:
        if isinstance(base, ast.Name) and base.id in classes and classes[base.id] is not klass:
            out.update(_members(classes[base.id], classes))
    for item in klass.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[item.name] = item
        elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            out[item.target.id] = item
        elif isinstance(item, ast.Assign):
            out.update({t.id: item for t in item.targets if isinstance(t, ast.Name)})
    return out


def _accepts(fn: ast.FunctionDef | ast.AsyncFunctionDef, sig: inspect.Signature) -> bool:
    """Whether the method can be called the way the protocol declares it."""
    args = fn.args
    capacity = len(args.posonlyargs) + len(args.args) - 1
    required = max(capacity - len(args.defaults), 0)
    params = list(sig.parameters.values())[1:]
    kinds = inspect.Parameter
    given = [p for p in params if p.kind in (kinds.POSITIONAL_ONLY, kinds.POSITIONAL_OR_KEYWORD)]
    if (len(given) > capacity and args.vararg is None) or required > len(given):
        return False
    if any(p.kind is kinds.VAR_POSITIONAL for p in params) and args.vararg is None:
        return False
    if any(p.kind is kinds.VAR_KEYWORD for p in params) and args.kwarg is None:
        return False
    keyword_only = {a.arg for a in args.kwonlyargs}
    return all(
        p.name in keyword_only or args.kwarg is not None
        for p in params
        if p.kind is kinds.KEYWORD_ONLY
    )


def _matches(klass: ast.ClassDef, proto: type, classes: Mapping[str, ast.ClassDef]) -> bool:
    """Structural match: every protocol method and property exists, with a compatible signature."""
    have = _members(klass, classes)
    checked = 0
    for base in proto.__mro__:
        if not (getattr(base, "_is_protocol", False) and _is_engine(base.__module__)):
            continue
        for name, value in vars(base).items():
            if name.startswith("_"):
                continue
            if isinstance(value, property):
                ok = name in have
            elif inspect.isfunction(value):
                member = have.get(name)
                ok = isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and _accepts(
                    member, inspect.signature(value)
                )
            else:
                continue
            if not ok:
                return False
            checked += 1
    return checked > 0


def scan_tree(root: Path, repo: str) -> list[Use]:
    """Every use of an engine object in the production source of one repository tree."""
    subtree = root / SUBTREES[repo]
    files = sorted(
        p
        for p in subtree.rglob("*.py")
        if "tests" not in p.relative_to(subtree).parts and "__pycache__" not in p.parts
    )
    if not files:
        raise ScanInputError(f"{repo}: no production .py file under {subtree}")
    uses: set[Use] = set()
    for path in files:
        scan = _FileScan(
            repo, path.relative_to(root).as_posix(), ast.parse(path.read_text("utf-8"))
        )
        scan.run()
        uses |= scan.uses
    return sorted(uses)


@functools.cache
def real_exclusions() -> tuple[dict[str, str], dict[str, object]]:
    """The registry rows as qualified name to category, and the engine objects they name."""
    reached = tc.closure(rs.kept_starts()).reached
    return {n: e.category for n, e in rs.closure_exclusions().items()}, dict(reached)


def main(argv: list[str]) -> int:
    trees = dict(zip(argv[::2], argv[1::2], strict=False))
    if len(argv) != 4 or set(trees) != {"--cli", "--platform"}:
        print("usage: --cli <CLI tree> --platform <platform tree>", file=sys.stderr)
        return 2
    try:
        uses = scan_tree(Path(trees["--cli"]), "cli")
        uses += scan_tree(Path(trees["--platform"]), "platform")
    except ScanInputError as exc:
        print(f"scan input error: {exc}", file=sys.stderr)
        return 2
    exclusions, objects = real_exclusions()
    findings = check(exclusions, uses, objects)
    print("\n".join(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
