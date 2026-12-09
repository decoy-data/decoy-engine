"""F31 AE1c2: no literal message of a simple engine error is left unwrapped in ``src/``.

Four rules, all on the syntax tree of the real package:

- zero: the codemod finds no ``convert`` row (no baseline);
- reason: every ``hand`` row has the reason ``shaped_class``;
- control: a ``.const(...)`` argument on a shaped engine error needs a control in
  ``CONTROLLED_CLASSES``;
- never-wrap: a ``.const(...)`` argument on a closed-token class is always a finding.

The control and never-wrap rules are a second small walk, because the codemod counts a wrapped
``message=`` keyword on a shaped class as ``other`` and matches the receiver name ``SafeText``
only. Here any ``.const`` receiver counts, so an alias is seen.
"""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from tests.sentry.safe_output._error_literal_sets import CONTROLLED_CLASSES, NEVER_WRAP_CLASSES

ROOT = Path(__file__).resolve().parents[3]
SRC_ROOT = ROOT / "src" / "decoy_engine"

BASE_ERRORS = """\
class DecoyError(Exception):
    pass


class Simple(DecoyError):
    pass


class Shaped(DecoyError):
    def __init__(self, *, code: str, message: str) -> None:
        self.message = message
        super().__init__(message)


class ScanSetReadError(DecoyError):
    def __init__(self, check: str) -> None:
        super().__init__(check)
"""


def _load_tool() -> ModuleType:
    path = ROOT / "scripts" / "dev" / "codemods" / "safe_text_const.py"
    spec = importlib.util.spec_from_file_location("safe_text_const_ae1c2", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TOOL = _load_tool()


def _is_const_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "const"
    )


def wrapped_findings(
    src_root: Path, controlled: frozenset[str], never: frozenset[str]
) -> list[str]:
    """One ``path:line Class reason`` per wrapped argument the control or never-wrap rule bars."""
    table = TOOL.class_table(src_root)
    found: list[str] = []
    for path in sorted(src_root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        aliases, outside = TOOL._imports(tree)
        shown = path.relative_to(src_root).as_posix()
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            func = call.func
            if isinstance(func, ast.Name):
                local, cls = func.id, aliases.get(func.id, func.id)
            elif isinstance(func, ast.Attribute):
                local = cls = func.attr
            else:
                continue
            if TOOL._kind(cls, table) != "shaped" or {local, cls} & outside:
                continue
            args = [*call.args, *(k.value for k in call.keywords)]
            if not any(_is_const_call(a) for a in args):
                continue
            if cls in never:
                found.append(f"{shown}:{call.lineno} {cls} never_wrap")
            elif cls not in controlled:
                found.append(f"{shown}:{call.lineno} {cls} no_control")
    return found


def _tree(tmp_path: Path, **files: str) -> Path:
    root = tmp_path / "src" / "decoy_engine"
    root.mkdir(parents=True)
    (root / "errors.py").write_text(BASE_ERRORS, encoding="utf-8")
    for name, text in files.items():
        (root / f"{name}.py").write_text(text, encoding="utf-8")
    return root


def _counts(root: Path) -> tuple[list[str], dict[str, int]]:
    return TOOL.classify(root, None)


# AT-L1
def test_no_literal_message_of_a_simple_error_is_unwrapped() -> None:
    rows, counts = _counts(SRC_ROOT)
    assert [r for r in rows if r.startswith("convert ")] == []
    assert counts["convert"] == 0


def test_every_hand_row_is_a_shaped_class() -> None:
    rows, _ = _counts(SRC_ROOT)
    hand = [r for r in rows if r.startswith("hand ")]
    assert hand  # the walk sees the shaped classes
    assert [r for r in hand if not r.endswith(" shaped_class")] == []


# AT-L3
@pytest.mark.parametrize(
    "use",
    [
        "from .errors import Simple\n\n\ndef f() -> None:\n    raise Simple('m')\n",
        "from .errors import Simple as Alias\n\n\ndef f() -> None:\n    raise Alias('m')\n",
    ],
    ids=["bare", "alias"],
)
def test_an_unwrapped_simple_literal_is_one_finding(tmp_path: Path, use: str) -> None:
    root = _tree(tmp_path, use=use)
    rows, counts = _counts(root)
    assert [r for r in rows if r.startswith("convert ")] == [
        "convert src/decoy_engine/use.py:5 Simple"
    ]
    assert counts["convert"] == 1


def test_a_wrapped_simple_literal_is_no_finding(tmp_path: Path) -> None:
    use = (
        "from ._safe_text import SafeText\n"
        "from .errors import Simple\n\n\n"
        "def f() -> None:\n    raise Simple(SafeText.const('m'))\n"
    )
    rows, counts = _counts(_tree(tmp_path, use=use))
    assert counts["convert"] == 0
    assert any(r.startswith("done ") for r in rows)


# AT-L4
_SHAPED_CALLS = [
    "Shaped(code='c', message=SafeText.const('m'))",
    "Shaped(SafeText.const('m'), code='c')",
]


@pytest.mark.parametrize("call", _SHAPED_CALLS)
def test_a_wrapped_shaped_class_needs_a_control(tmp_path: Path, call: str) -> None:
    use = f"from .errors import Shaped\n\n\ndef f() -> None:\n    raise {call}\n"
    root = _tree(tmp_path, use=use)
    assert wrapped_findings(root, frozenset(), frozenset()) == ["use.py:5 Shaped no_control"]
    assert wrapped_findings(root, frozenset({"Shaped"}), frozenset()) == []


def test_an_alias_of_the_wrapper_is_seen(tmp_path: Path) -> None:
    use = (
        "from .errors import Shaped\n"
        "ST = SafeText\n\n\n"
        "def f() -> None:\n    raise Shaped(code='c', message=ST.const('x'))\n"
    )
    root = _tree(tmp_path, use=use)
    assert wrapped_findings(root, frozenset(), frozenset()) == ["use.py:6 Shaped no_control"]


def test_a_closed_token_is_never_wrapped_even_with_a_control(tmp_path: Path) -> None:
    use = (
        "from .errors import ScanSetReadError\n\n\n"
        "def f() -> None:\n    raise ScanSetReadError(SafeText.const('invalid'))\n"
    )
    root = _tree(tmp_path, use=use)
    both = frozenset({"ScanSetReadError"})
    assert wrapped_findings(root, both, both) == ["use.py:5 ScanSetReadError never_wrap"]


def test_an_unwrapped_shaped_class_is_not_a_finding(tmp_path: Path) -> None:
    use = "from .errors import Shaped\n\n\ndef f() -> None:\n    raise Shaped(code='c', message='m')\n"
    assert wrapped_findings(_tree(tmp_path, use=use), frozenset(), frozenset()) == []


def test_no_shaped_class_in_src_is_wrapped() -> None:
    assert wrapped_findings(SRC_ROOT, CONTROLLED_CLASSES, NEVER_WRAP_CLASSES) == []


def test_each_never_wrap_name_is_a_shaped_engine_error() -> None:
    table = TOOL.class_table(SRC_ROOT)
    assert {n: TOOL._kind(n, table) for n in NEVER_WRAP_CLASSES} == dict.fromkeys(
        NEVER_WRAP_CLASSES, "shaped"
    )
