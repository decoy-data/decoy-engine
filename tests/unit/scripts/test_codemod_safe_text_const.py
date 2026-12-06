"""F31 AE1c1 AT-1 to AT-7: the SafeText literal codemod `scripts/dev/codemods/safe_text_const.py`."""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[3]
CANARY = "CANARY-message-text-7731"
IMPORT = "from decoy_engine._safe_text import SafeText\n"

BASE_ERRORS = """\
class DecoyError(Exception):
    pass


class X(DecoyError):
    pass


class ValidationError(DecoyError):
    pass
"""


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool() -> ModuleType:
    return _load("safe_text_const", REPO / "scripts" / "dev" / "codemods" / "safe_text_const.py")


@pytest.fixture(scope="module")
def literal_rule() -> ModuleType:
    return _load(
        "safe_text_literals_rule",
        REPO / "tests" / "sentry" / "safe_output" / "test_safe_text_literals.py",
    )


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    """A small `src/decoy_engine` tree; `errors.py` holds the base classes unless given."""
    root = tmp_path / "src" / "decoy_engine"
    root.mkdir(parents=True)
    files = {"errors.py": BASE_ERRORS, **files}
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    return root


def _rewrite(tool: ModuleType, tmp_path: Path, body: str) -> str:
    """`rewrite` on `body` as module `m.py`, with the base classes beside it."""
    root = _tree(tmp_path, {"m.py": body})
    return tool.rewrite(body, tool.class_table(root))


def _classify(tool: ModuleType, root: Path) -> tuple[list[str], dict[str, int]]:
    return tool.classify(root, None)


UNCHANGED = [
    'x = ValueError("m")\n',
    'from pydantic import ValidationError\nx = ValidationError("m")\n',
]
# `X(...)` calls whose first argument is not a plain string literal: unchanged, counted as other
NON_LITERAL = [
    "x = X(name)\n",
    'x = X(f"{v}")\n',
    'x = X("a" f"{v}")\n',
    'x = X("a" + v)\n',
    'x = X("%s" % v)\n',
    "x = X(str(e))\n",
    'x = X(b"m")\n',
    'x = X("m" if c else v)\n',
]
# sources whose rewrite the proof must accept
PROOF_SOURCES = [
    'import os\nraise X("m")\n',
    'import os\nraise X(("m"))\n',
    'import os\nraise X(\n    "a "\n    "b"\n)\n',
    'import os\nimport decoy_engine.errors as errors\nraise errors.X("m")\n',
    'import os\nfrom decoy_engine.errors import X as Y\nraise Y("m")\n',
    'import os\nerr = X("m")\n',
    'import os\nkeep(X("m"), 1)\n',
    'import os\nnote = "\u00e9"; err = X("\u00e9")\n',
    f"import os\nraise X({CANARY!r})\n",
]


def test_at1_exact_text(tool: ModuleType, tmp_path: Path) -> None:
    src = 'import os\nraise X("m")\n'
    assert _rewrite(tool, tmp_path, src) == f'import os\n{IMPORT}raise X(SafeText.const("m"))\n'


def test_at1_exact_text_implicit_concatenation(tool: ModuleType, tmp_path: Path) -> None:
    src = 'import os\nraise X(\n    "a "\n    "b"\n)\n'
    want = f'import os\n{IMPORT}raise X(\n    SafeText.const("a "\n    "b")\n)\n'
    assert _rewrite(tool, tmp_path, src) == want


def test_at1_exact_text_non_ascii(tool: ModuleType, tmp_path: Path) -> None:
    src = 'import os\nnote = "é"; err = X("é")\n'
    want = f'import os\n{IMPORT}note = "é"; err = X(SafeText.const("é"))\n'
    assert _rewrite(tool, tmp_path, src) == want


def test_at1_exact_text_alias_and_dotted(tool: ModuleType, tmp_path: Path) -> None:
    alias = 'from decoy_engine.errors import X as Y\nraise Y("m")\n'
    want = f'from decoy_engine.errors import X as Y\n{IMPORT}raise Y(SafeText.const("m"))\n'
    assert _rewrite(tool, tmp_path, alias) == want
    dotted = 'import decoy_engine.errors as errors\nraise errors.X("m")\n'
    want = f'import decoy_engine.errors as errors\n{IMPORT}raise errors.X(SafeText.const("m"))\n'
    assert _rewrite(tool, tmp_path / "b", dotted) == want


def test_at1_exact_text_paren_outside_raise_nested(tool: ModuleType, tmp_path: Path) -> None:
    pre = "import os\n"
    cases = {
        'raise X(("m"))\n': 'raise X((SafeText.const("m")))\n',
        'err = X("m")\n': 'err = X(SafeText.const("m"))\n',
        'keep(X("m"), 1)\n': 'keep(X(SafeText.const("m")), 1)\n',
    }
    for i, (src, out) in enumerate(cases.items()):
        assert _rewrite(tool, tmp_path / str(i), pre + src) == f"{pre}{IMPORT}{out}"


@pytest.mark.parametrize("body", UNCHANGED + NON_LITERAL)
def test_at1_unchanged(tool: ModuleType, tmp_path: Path, body: str) -> None:
    src = "import os\n" + body
    assert _rewrite(tool, tmp_path, src) == src


def test_at1_foreign_class_of_the_same_name_is_not_a_site(tool: ModuleType, tmp_path: Path) -> None:
    """The tree has an engine `ValidationError`; only the call that imports it from the engine
    converts. The pydantic one stays as it is."""
    foreign = 'from pydantic import ValidationError\nraise ValidationError("m")\n'
    engine = 'from decoy_engine.errors import ValidationError\nraise ValidationError("m")\n'
    root = _tree(tmp_path, {"foreign.py": foreign, "engine.py": engine})
    table = tool.class_table(root)
    assert tool.rewrite(foreign, table) == foreign
    assert tool.rewrite(engine, table) == (
        f"from decoy_engine.errors import ValidationError\n{IMPORT}"
        'raise ValidationError(SafeText.const("m"))\n'
    )
    rows, _ = _classify(tool, root)
    assert rows == [
        "import src/decoy_engine/engine.py",
        "convert src/decoy_engine/engine.py:2 ValidationError",
    ]


def test_at1_existing_wrapper_is_done_and_unchanged(tool: ModuleType, tmp_path: Path) -> None:
    src = 'import os\nx = X(SafeText.const("m"))\n'
    root = _tree(tmp_path, {"m.py": src})
    rows, counts = _classify(tool, root)
    assert rows == ["done src/decoy_engine/m.py:2 X"]
    assert counts == {"convert": 0, "done": 1, "hand": 0, "other": 0}
    assert tool.rewrite(src, tool.class_table(root)) == src


def test_at1_non_literals_count_as_other_with_no_row(tool: ModuleType, tmp_path: Path) -> None:
    non_literal = NON_LITERAL
    root = _tree(tmp_path, {"m.py": "import os\n" + "".join(non_literal)})
    rows, counts = _classify(tool, root)
    assert [r for r in rows if "m.py" in r] == []
    assert counts["other"] == len(non_literal)
    assert counts["convert"] == 0


# ----- AT-2: which classes convert --------------------------------------------------------------

SHAPED = {
    "own init": "class S(DecoyError):\n    def __init__(self, m):\n        self.m = m\n",
    "str": "class S(DecoyError):\n    def __str__(self):\n        return 'x'\n",
    "reduce": "class S(DecoyError):\n    def __reduce__(self):\n        return (S, ())\n",
    "decorated": "@dec\nclass S(DecoyError):\n    pass\n",
    "assigned mark": "class S(DecoyError):\n    __init__ = None\n",
    "unknown base": "class S(DecoyError, Mystery):\n    pass\n",
    "marked mixin": (
        "class _Mix:\n    def __init__(self, m):\n        self.m = m\n\n\n"
        "class S(_Mix, DecoyError):\n    pass\n"
    ),
}


@pytest.mark.parametrize("shape", sorted(SHAPED))
def test_at2_shaped_class_is_a_hand_row(tool: ModuleType, tmp_path: Path, shape: str) -> None:
    body = f'import os\n{SHAPED[shape]}\nraise S("m")\n'
    root = _tree(tmp_path, {"m.py": body})
    rows, counts = _classify(tool, root)
    line = len(body.splitlines())
    assert rows == [f"hand src/decoy_engine/m.py:{line} S shaped_class"]
    assert counts == {"convert": 0, "done": 0, "hand": 1, "other": 0}
    assert tool.rewrite(body, tool.class_table(root)) == body


def test_at2_message_keyword_on_shaped_class(tool: ModuleType, tmp_path: Path) -> None:
    body = (
        "import os\nclass S(DecoyError):\n    def __init__(self, message):\n        pass\n\n"
        '\nraise S(message="m")\n'
    )
    rows, _ = _classify(tool, _tree(tmp_path, {"m.py": body}))
    assert rows == ["hand src/decoy_engine/m.py:7 S shaped_class"]


def test_at2_extra_arguments(tool: ModuleType, tmp_path: Path) -> None:
    body = (
        'import os\nraise X("m", 1)\nraise X("m", code="c")\nraise X("m", *a)\nraise X("m", **k)\n'
    )
    root = _tree(tmp_path, {"m.py": body})
    rows, _ = _classify(tool, root)
    assert rows == [f"hand src/decoy_engine/m.py:{n} X extra_args" for n in (2, 3, 4, 5)]
    assert tool.rewrite(body, tool.class_table(root)) == body


def test_at2_ambiguous_name(tool: ModuleType, tmp_path: Path) -> None:
    body = 'import os\nraise X("m")\n'
    root = _tree(tmp_path, {"m.py": body, "other.py": "class X(DecoyError):\n    pass\n"})
    rows, _ = _classify(tool, root)
    assert rows == ["hand src/decoy_engine/m.py:2 X ambiguous_name"]
    assert tool.rewrite(body, tool.class_table(root)) == body


def test_at2_safe_text_name_taken(tool: ModuleType, tmp_path: Path) -> None:
    body = 'import os\nSafeText = 1\nraise X("m")\n'
    root = _tree(tmp_path, {"m.py": body})
    rows, _ = _classify(tool, root)
    assert rows == ["hand src/decoy_engine/m.py:3 X safe_text_name_taken"]
    assert tool.rewrite(body, tool.class_table(root)) == body


def test_at2_root_marks_are_skipped_and_mixin_walk_converts(
    tool: ModuleType, tmp_path: Path
) -> None:
    errors = (
        "class DecoyError(Exception):\n    def __init__(self, *a):\n        super().__init__(*a)\n\n\n"
        "class X(DecoyError):\n    pass\n"
    )
    body = 'import os\nraise X("m")\n'
    root = _tree(tmp_path, {"errors.py": errors, "m.py": body})
    rows, counts = _classify(tool, root)
    assert rows == ["import src/decoy_engine/m.py", "convert src/decoy_engine/m.py:2 X"]
    assert counts["convert"] == 1
    assert (
        tool.rewrite(body, tool.class_table(root))
        == f'import os\n{IMPORT}raise X(SafeText.const("m"))\n'
    )


def test_at2_not_error_mixin_does_not_convert(tool: ModuleType, tmp_path: Path) -> None:
    """A class under a non-error mixin that has an `__init__` stays a hand row."""
    mixin = "class _Mix:\n    def __init__(self, m):\n        self.m = m\n"
    errors = BASE_ERRORS + "\n\n" + mixin + "\n\nclass Y(_Mix, DecoyError):\n    pass\n"
    body = 'import os\nraise Y("m")\n'
    root = _tree(tmp_path, {"errors.py": errors, "m.py": body})
    rows, _ = _classify(tool, root)
    assert rows == ["hand src/decoy_engine/m.py:2 Y shaped_class"]


# ----- AT-3: the import --------------------------------------------------------------------------


def test_at3_import_added_once_after_last_top_level_import(
    tool: ModuleType, tmp_path: Path
) -> None:
    body = 'import os\nimport sys\n\n\ndef f():\n    raise X("a")\n\n\ndef g():\n    raise X("b")\n'
    got = _rewrite(tool, tmp_path, body)
    assert got.count(IMPORT) == 1
    assert got.startswith(f"import os\nimport sys\n{IMPORT}\n\n")
    assert got.count("SafeText.const(") == 2


@pytest.mark.parametrize(
    "line",
    [
        "from decoy_engine._safe_text import SafeText\n",
        "from decoy_engine.safe_output import SafeText\n",
        "from decoy_engine._safe_text import SafeText as SafeText\n",
    ],
)
def test_at3_existing_binding_gets_no_second_import(
    tool: ModuleType, tmp_path: Path, line: str
) -> None:
    body = f'{line}raise X("m")\n'
    want = f'{line}raise X(SafeText.const("m"))\n'
    root = _tree(tmp_path, {"m.py": body})
    assert tool.rewrite(body, tool.class_table(root)) == want
    rows, _ = _classify(tool, root)
    assert not any(r.startswith("import ") for r in rows)


def test_at3_alias_only_gets_the_plain_import(tool: ModuleType, tmp_path: Path) -> None:
    alias = "from decoy_engine._safe_text import SafeText as ST\n"
    body = f'{alias}raise X("m")\n'
    want = f'{alias}{IMPORT}raise X(SafeText.const("m"))\n'
    assert _rewrite(tool, tmp_path, body) == want


def test_at3_conflicting_binding_refuses(tool: ModuleType, tmp_path: Path) -> None:
    taken = "from decoy_engine._safe_text import SafeName as SafeText\n"
    body = f'{taken}raise X("m")\n'
    root = _tree(tmp_path, {"m.py": body})
    rows, _ = _classify(tool, root)
    assert rows == ["hand src/decoy_engine/m.py:2 X safe_text_name_taken"]
    assert tool.rewrite(body, tool.class_table(root)) == body


def test_at3_no_top_level_import(tool: ModuleType, tmp_path: Path) -> None:
    body = 'raise X("m")\n'
    root = _tree(tmp_path, {"m.py": body})
    rows, _ = _classify(tool, root)
    assert rows == ["hand src/decoy_engine/m.py:1 X no_import_block"]
    assert tool.rewrite(body, tool.class_table(root)) == body


def test_at3_type_checking_import_is_not_the_anchor(tool: ModuleType, tmp_path: Path) -> None:
    body = (
        "import os\nfrom typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    import sys\n\n"
        'raise X("m")\n'
    )
    got = _rewrite(tool, tmp_path, body)
    assert got.splitlines()[:3] == ["import os", "from typing import TYPE_CHECKING", IMPORT.strip()]


def test_at3_multi_line_import_gets_the_line_after_the_parenthesis(
    tool: ModuleType, tmp_path: Path
) -> None:
    body = 'import os\nfrom decoy_engine.errors import (\n    X,\n)\nraise X("m")\n'
    got = _rewrite(tool, tmp_path, body)
    assert (
        got
        == f'import os\nfrom decoy_engine.errors import (\n    X,\n)\n{IMPORT}raise X(SafeText.const("m"))\n'
    )
    ast.parse(got)


def test_at3_import_rows_list_the_file(tool: ModuleType, tmp_path: Path) -> None:
    root = _tree(tmp_path, {"m.py": 'import os\nraise X("m")\n'})
    rows, counts = _classify(tool, root)
    assert rows == ["import src/decoy_engine/m.py", "convert src/decoy_engine/m.py:2 X"]
    assert counts == {"convert": 1, "done": 0, "hand": 0, "other": 0}


# ----- AT-4: apply twice -------------------------------------------------------------------------


def test_at4_second_apply_changes_nothing(tool: ModuleType, tmp_path: Path, capsys) -> None:
    root = _tree(tmp_path, {"m.py": 'import os\nraise X("m")\nraise X("n")\n'})
    target = root / "m.py"
    assert tool.main(["check"], src_root=root) == 1
    assert tool.main(["apply"], src_root=root) == 0
    first = target.read_bytes()
    assert tool.main(["apply"], src_root=root) == 0
    assert target.read_bytes() == first
    capsys.readouterr()
    assert tool.main(["check"], src_root=root) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[-1] == "summary convert=0 done=2 hand=0 other=0"


# ----- AT-5: the proof ---------------------------------------------------------------------------


def test_at5_proof_accepts_every_golden_pair(tool: ModuleType, tmp_path: Path) -> None:
    for i, src in enumerate(PROOF_SOURCES):
        out = _rewrite(tool, tmp_path / str(i), src)
        assert tool.proof(src, out)


def test_at5_proof_refuses_a_changed_literal(tool: ModuleType) -> None:
    old = 'import os\nraise X("message")\n'
    new = f'import os\n{IMPORT}raise X(SafeText.const("messagE"))\n'
    assert not tool.proof(old, new)


def test_at5_proof_refuses_a_wrapped_non_literal(tool: ModuleType) -> None:
    old = "import os\nraise X(name)\n"
    new = f"import os\n{IMPORT}raise X(SafeText.const(name))\n"
    assert not tool.proof(old, new)


def test_at5_apply_writes_nothing_when_the_proof_fails(
    tool: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    body = f'import os\nraise X("{CANARY}")\n'
    root = _tree(tmp_path, {"m.py": body})
    monkeypatch.setattr(
        tool, "rewrite", lambda source, table: source.replace(CANARY, CANARY[:-1] + "0")
    )
    assert tool.main(["apply"], src_root=root) == 2
    assert (root / "m.py").read_text(encoding="utf-8") == body
    captured = capsys.readouterr()
    assert "m.py" in captured.err
    assert CANARY not in captured.out + captured.err


def test_at5_proof_refuses_a_dropped_existing_wrapper(tool: ModuleType) -> None:
    old = f'import os\n{IMPORT}a = X(SafeText.const("one"))\nb = X("two")\n'
    new = f'import os\n{IMPORT}a = X("one")\nb = X(SafeText.const("two"))\n'
    assert not tool.proof(old, new)
    kept = f'import os\n{IMPORT}a = X(SafeText.const("one"))\nb = X(SafeText.const("two"))\n'
    assert tool.proof(old, kept)


def test_at5_apply_refuses_a_rewriter_that_drops_an_existing_wrapper(
    tool: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    body = f'import os\n{IMPORT}a = X(SafeText.const("one"))\nb = X("two")\n'
    root = _tree(tmp_path, {"m.py": body})
    swapped = f'import os\n{IMPORT}a = X("one")\nb = X(SafeText.const("two"))\n'
    real = tool.rewrite
    monkeypatch.setattr(
        tool, "rewrite", lambda source, table: swapped if source == body else real(source, table)
    )
    assert tool.main(["apply"], src_root=root) == 2
    assert (root / "m.py").read_text(encoding="utf-8") == body
    assert "m.py" in capsys.readouterr().err


def test_at5_apply_writes_no_file_when_a_later_file_fails(
    tool: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    first = 'import os\nraise X("first")\n'
    second = 'import os\nraise X("second")\n'
    root = _tree(tmp_path, {"a.py": first, "b.py": second})
    real = tool.rewrite
    monkeypatch.setattr(
        tool,
        "rewrite",
        lambda source, table: (
            source.replace("second", "secone") if source == second else real(source, table)
        ),
    )
    assert tool.main(["apply"], src_root=root) == 2
    assert (root / "a.py").read_text(encoding="utf-8") == first
    assert (root / "b.py").read_text(encoding="utf-8") == second
    assert "b.py" in capsys.readouterr().err


def test_at5_apply_refuses_a_rewrite_that_does_not_parse(
    tool: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    body = f'import os\nraise X("{CANARY}")\n'
    root = _tree(tmp_path, {"m.py": body})
    broken = f'raise X(("{CANARY}"\n'
    monkeypatch.setattr(
        tool, "rewrite", lambda source, table: broken if CANARY in source else source
    )
    assert tool.main(["apply"], src_root=root) == 2
    assert (root / "m.py").read_text(encoding="utf-8") == body
    captured = capsys.readouterr()
    assert "m.py" in captured.err
    assert CANARY not in captured.out + captured.err
    assert not tool.proof(body, "def (:\n")


def test_at5_apply_refuses_a_wrapped_name(
    tool: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = "import os\nraise X(name)\n"
    root = _tree(tmp_path, {"m.py": body})
    monkeypatch.setattr(
        tool, "rewrite", lambda source, table: source.replace("X(name)", "X(SafeText.const(name))")
    )
    assert tool.main(["apply"], src_root=root) == 2
    assert (root / "m.py").read_text(encoding="utf-8") == body


# ----- AT-6: the real tree, read only ------------------------------------------------------------


def test_at6_real_tree_rewrites_cleanly(tool: ModuleType, literal_rule: ModuleType) -> None:
    src_root = REPO / "src" / "decoy_engine"
    rows, counts = tool.classify(src_root, None)
    assert rows == sorted(rows, key=tool.row_key)
    assert all(r.split(" ")[1].split(":")[0].startswith("src/decoy_engine/") for r in rows)
    assert counts["convert"] + counts["done"] >= 1
    table = tool.class_table(src_root)
    files = {r.split(" ")[1].split(":")[0] for r in rows if r.startswith("convert ")}
    for rel in sorted(files):
        old = (REPO / rel).read_text(encoding="utf-8")
        new = tool.rewrite(old, table)
        ast.parse(new)
        assert tool.proof(old, new), rel
        assert literal_rule.violations(new, rel) == [], rel


# ----- AT-7: the command -------------------------------------------------------------------------


def test_at7_check_prints_rows_and_never_the_literal(
    tool: ModuleType, tmp_path: Path, capsys
) -> None:
    root = _tree(tmp_path, {"m.py": f'import os\nraise X("{CANARY}")\n'})
    assert tool.main(["check"], src_root=root) == 1
    out = capsys.readouterr().out
    assert "convert src/decoy_engine/m.py:2 X" in out
    assert out.splitlines()[-1] == "summary convert=1 done=0 hand=0 other=0"
    assert CANARY not in out
    assert tool.main(["apply"], src_root=root) == 0
    assert CANARY not in capsys.readouterr().out
    assert CANARY in (root / "m.py").read_text(encoding="utf-8")


def test_at7_bad_mode_and_outside_path(tool: ModuleType, tmp_path: Path) -> None:
    root = _tree(tmp_path, {"m.py": "import os\n"})
    assert tool.main(["fix"], src_root=root) == 2
    outside = tmp_path / "elsewhere.py"
    outside.write_text("x = 1\n", encoding="utf-8")
    assert tool.main(["check", str(outside)], src_root=root) == 2


def test_at7_unparsable_file_exits_two_naming_the_path(
    tool: ModuleType, tmp_path: Path, capsys
) -> None:
    root = _tree(tmp_path, {"bad.py": "def (:\n"})
    assert tool.main(["check"], src_root=root) == 2
    assert "bad.py" in capsys.readouterr().err


def test_at7_command_line_rejects_a_bad_mode() -> None:
    script = REPO / "scripts" / "dev" / "codemods" / "safe_text_const.py"
    done = subprocess.run(  # noqa: S603
        [sys.executable, str(script), "fix"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 2
