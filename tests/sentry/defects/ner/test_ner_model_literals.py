"""A NER model name is spelled in one table, and the default is read through one resolver.

Row 32c A-1. Two rules over every module under `src/decoy_engine`, `scripts` and `examples`:

1. The family prefix `en_core_web_` appears only at the allowed sites: the default constant, the
   wheel pins, the calibrated rates and the wizard example. The scan folds constant expressions
   (concatenation, f-strings, names bound to a constant) so a spelling built from parts is seen.
   Docstrings are prose and are skipped.
2. A read of `DEFAULT_NER_MODEL` (the name, an import of it, or an attribute of any module) stays
   at the sites that own the default. Every other reader calls `resolve_ner_model`, so a change
   of the default is one edit and no route keeps its own copy.

The allowlists key on `(path, scope)`: the outermost enclosing function or class, or the
module-level name being assigned. An entry that no longer matches a real site fails the test.
"""

from __future__ import annotations

import ast
import collections
from pathlib import Path

import pytest

from tests.sentry.defects._defect_scan import ROOT, ModuleIndex, module_name

FAMILY = "en_core_web_"
DEFAULT = "DEFAULT_NER_MODEL"
SCAN_DIRS = ("src/decoy_engine", "scripts", "examples")

NER = "src/decoy_engine/detection/ner.py"
LITERAL_SITES = {
    (NER, "DEFAULT_NER_MODEL"),
    (NER, "NER_MODEL_WHEELS"),
    ("src/decoy_engine/detection/_ner_rate.py", "NER_MIN_RATES"),
    ("src/decoy_engine/execution/_strategies/_ner_config.py", "NER_WIZARD_OPTIONS"),
}
# Exact count of mentions of the default per (path, innermost scope). A new read, a second
# read in an owning scope, or a removed one all change a count and fail the test.
DEFAULT_READS: dict[tuple[str, str], int] = {
    (NER, "DEFAULT_NER_MODEL"): 1,
    (NER, "resolve_ner_model"): 1,
    (NER, "is_default_ner_model"): 1,
    (NER, "installed_model_version"): 1,
    (NER, "model_installed"): 1,
    (NER, "iter_ner_spans"): 1,
    (NER, "iter_ner_spans_batch"): 1,
    ("src/decoy_engine/detection/__init__.py", "<module>"): 1,
    ("src/decoy_engine/config/_pre_scan.py", "<module>"): 1,
    ("src/decoy_engine/config/_pre_scan.py", "PreScanConfig.ner_model"): 1,
    ("src/decoy_engine/config/_post_scan.py", "<module>"): 1,
    ("src/decoy_engine/config/_post_scan.py", "PostScanConfig.ner_model"): 1,
    ("examples/ner_redaction_demo.py", "<module>"): 3,
}

Sites = set[tuple[str, str]]


def _is_str(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _strip_docstrings(tree: ast.Module) -> None:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr) and _is_str(node.body[0].value):
                node.body[0] = ast.Pass()


class _Scan(ast.NodeVisitor):
    def __init__(self, index: ModuleIndex, mod: str) -> None:
        self.index = index
        self.mod = mod
        self.scope: list[str] = []
        self.literals: list[str] = []

    def _where(self) -> str:
        return self.scope[0] if self.scope else "<module>"

    def _in(self, name: str, node: ast.AST) -> None:
        self.scope.append(name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._in(node.name, node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._in(node.name, node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._in(node.name, node)

    def visit_Assign(self, node: ast.Assign) -> None:
        self._assign(node, node.targets[0] if len(node.targets) == 1 else None)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._assign(node, node.target)

    def _assign(self, node: ast.Assign | ast.AnnAssign, target: ast.expr | None) -> None:
        if not self.scope and isinstance(target, ast.Name):
            self._in(target.id, node)
        else:
            self.generic_visit(node)

    def _string_root(self, node: ast.expr) -> None:
        text = self.index.fold_string(self.mod, node)
        if text is None:
            text = "\n".join(self.index.string_fragments(self.mod, node))
        if FAMILY in text:
            self.literals.append(self._where())

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            self._string_root(node)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        self._string_root(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if isinstance(node.op, ast.Add) and self.index.fold_string(self.mod, node) is not None:
            self._string_root(node)
        else:
            self.generic_visit(node)


class _Reads(ast.NodeVisitor):
    """Counts every mention of the default, in any context, keyed by the innermost scope.

    The scope is the enclosing class and function path. An assignment directly in a class or
    module body adds its target name, so a field initializer and a method of one class differ.
    """

    def __init__(self) -> None:
        self.stack: list[tuple[str, str]] = []  # (name, "class" | "function" | "assign")
        self.counts: collections.Counter[str] = collections.Counter()

    def _hit(self) -> None:
        self.counts[".".join(name for name, _ in self.stack) or "<module>"] += 1

    def _in(self, name: str, kind: str, node: ast.AST) -> None:
        self.stack.append((name, kind))
        self.generic_visit(node)
        self.stack.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._in(node.name, "class", node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._in(node.name, "function", node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._in(node.name, "function", node)

    def _assign(self, node: ast.Assign | ast.AnnAssign, target: ast.expr | None) -> None:
        at_body = not self.stack or self.stack[-1][1] == "class"
        if at_body and isinstance(target, ast.Name):
            self._in(target.id, "assign", node)
        else:
            self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        self._assign(node, node.targets[0] if len(node.targets) == 1 else None)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._assign(node, node.target)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id == DEFAULT:
            self._hit()

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr == DEFAULT:
            self._hit()
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name == DEFAULT:
                self._hit()


Reads = dict[tuple[str, str], int]


def scan_tree(tree: ast.Module, rel: str, index: ModuleIndex, mod: str) -> tuple[Sites, Reads]:
    """The family-spelling sites and the per-scope count of default reads in one parsed module."""
    _strip_docstrings(tree)
    literals = _Scan(index, mod)
    literals.visit(tree)
    reads = _Reads()
    reads.visit(tree)
    return {(rel, s) for s in literals.literals}, {(rel, k): n for k, n in reads.counts.items()}


def real_sites() -> tuple[Sites, Reads]:
    literals: Sites = set()
    reads: Reads = {}
    for rel_dir in SCAN_DIRS:
        root = ROOT / rel_dir
        index = ModuleIndex(root)
        for path, tree in index.trees.items():
            found_l, found_r = scan_tree(
                tree, path.relative_to(ROOT).as_posix(), index, module_name(path, root)
            )
            literals |= found_l
            reads.update(found_r)
    return literals, reads


def test_the_model_family_is_spelled_at_the_allowed_sites_only() -> None:
    literals, _ = real_sites()
    assert literals == LITERAL_SITES


def test_the_default_is_read_at_the_owning_sites_only() -> None:
    _, reads = real_sites()
    assert reads == DEFAULT_READS


def _seeded(tmp_path: Path, source: str) -> tuple[Sites, Reads]:
    path = tmp_path / "seed.py"
    path.write_text(source, encoding="utf-8")
    index = ModuleIndex(tmp_path)
    (tree,) = index.trees.values()
    return scan_tree(tree, "seed.py", index, module_name(path, tmp_path))


@pytest.mark.parametrize(
    "source",
    [
        "def f(model='en_core_web_sm'):\n    return model\n",
        "def f():\n    return option('ner_model', 'str', 'en_core_web_md')\n",
        "def f(kind):\n    return f'en_core_web_{kind}'\n",
        "PART = 'en_core_'\ndef f():\n    return PART + 'web_sm'\n",
        "def f():\n    return 'en_core_' + 'web_' + 'md'\n",
        "NAME = 'en_core_web_sm'\ndef f():\n    return NAME\n",
    ],
    ids=["default-arg", "option-call", "f-string", "named-part", "concatenation", "named-constant"],
)
def test_the_scan_flags_each_seeded_spelling(tmp_path: Path, source: str) -> None:
    literals, _ = _seeded(tmp_path, source)
    assert literals, source


@pytest.mark.parametrize(
    "source",
    [
        "from decoy_engine.detection.ner import DEFAULT_NER_MODEL\n",
        "from decoy_engine.detection import ner\ndef f():\n    return ner.DEFAULT_NER_MODEL\n",
        "from decoy_engine.detection.ner import DEFAULT_NER_MODEL as D\n",
        "def f(cfg):\n    return cfg.get('ner_model') or DEFAULT_NER_MODEL\n",
        "from decoy_engine.detection import ner\ndef f():\n    return f'{ner.DEFAULT_NER_MODEL}'\n",
        "class C:\n    ner_model: str = DEFAULT_NER_MODEL\n    def dump(self):\n        return DEFAULT_NER_MODEL\n",
    ],
    ids=["import", "attribute", "alias", "fallback-read", "f-string", "method-of-owner"],
)
def test_the_scan_flags_each_seeded_default_read(tmp_path: Path, source: str) -> None:
    _, reads = _seeded(tmp_path, source)
    assert reads, source


def test_a_second_read_in_an_owning_class_is_a_separate_count(tmp_path: Path) -> None:
    _, reads = _seeded(
        tmp_path,
        "class C:\n    ner_model: str = DEFAULT_NER_MODEL\n    def dump(self):\n"
        "        return DEFAULT_NER_MODEL\n",
    )
    assert reads == {("seed.py", "C.ner_model"): 1, ("seed.py", "C.dump"): 1}


def test_prose_naming_a_model_is_not_a_site(tmp_path: Path) -> None:
    literals, reads = _seeded(
        tmp_path,
        '"""Uses en_core_web_sm and DEFAULT_NER_MODEL."""\n'
        'def f():\n    """Loads en_core_web_md."""\n    return 1\n'
        "class C:\n    '''en_core_web_sm'''\n",
    )
    assert (literals, reads) == (set(), {})
