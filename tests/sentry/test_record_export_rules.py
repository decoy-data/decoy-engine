"""Every writable record kind declares how its default export is proven value-free."""

from __future__ import annotations

import ast
import inspect
import re
from collections.abc import Iterator
from pathlib import Path
from types import UnionType
from typing import Annotated, Any, Union, get_args, get_origin

import pytest
from pydantic import BaseModel

from decoy_engine import records
from decoy_engine.records import _kinds, _registry  # noqa: F401
from decoy_engine.records._payloads import EvidencePayload, Name, RelPath
from decoy_engine.records._registry import KindSpec
from decoy_engine.run_result import RelPath as RunRelPath
from tests.unit.records._export_kinds import BUILDERS, export
from tests.unit.records._helpers import make, raw_of, seal

RECORDS = Path(records.__file__).parent


def test_every_writable_kind_declares_an_export_rule() -> None:
    writable = [s for s in records.registered_kinds() if not s.reserved]
    assert writable
    assert [s.kind for s in writable if s.export_rule is None] == []


def test_a_writable_kind_without_a_rule_cannot_be_registered() -> None:
    base = records.kind_spec("sample-run")
    assert base is not None
    with pytest.raises(ValueError):
        KindSpec(
            kind="x",
            payload_schema="x/v1",
            write_model=base.write_model,
            read_model=base.read_model,
            diff_rule="x",
            canary_fixture="x",
        )


def test_a_reserved_kind_declares_no_rule() -> None:
    with pytest.raises(ValueError):
        KindSpec(kind="x", payload_schema="x/v1", export_rule=lambda p: (p, False))


@pytest.mark.parametrize(
    "grammar",
    [
        r"sha256:\[0-9a-f\]\{64\}",
        r"\[a-z\]\[a-z0-9-\]\{0,63\}",
        r"\[1-9\]\[0-9\]\{0,3\}",
        r"\(\?:/v\|-\)",
    ],
)
def test_each_wire_grammar_is_spelled_once(grammar: str) -> None:
    holders = sorted(
        p.name for p in RECORDS.glob("*.py") if re.search(grammar, p.read_text(encoding="utf-8"))
    )
    assert holders == ["_grammar.py"]
    text = (RECORDS / "_grammar.py").read_text(encoding="utf-8")
    assert len(re.findall(grammar, text)) == 1, "spelled twice inside the grammar module"


# G1: every writable kind exports a clean record whole.


def _leaves(node: Any, pointer: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _leaves(value, f"{pointer}/{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _leaves(value, f"{pointer}/{index}")
    else:
        yield pointer, node


def _at(node: Any, pointer: str) -> Any:
    for part in pointer.split("/")[1:]:
        if isinstance(node, list):
            node = node[int(part)]
        elif isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return _MISSING
    return node


_MISSING = object()


def _declared(spec: KindSpec, pointer: str) -> bool:
    """True when ``pointer`` (with indexes) sits at or under a declared position of ``spec``."""
    parts = pointer.split("/")[1:]
    for pattern in (*spec.path_fields, *spec.name_fields, *spec.locator_fields):
        want = pattern.split("/")[1:]
        if want[-1] == "~keys":
            want = want[:-1]
        if len(parts) >= len(want) and all(
            w in ("*", p) for w, p in zip(want, parts[: len(want)], strict=True)
        ):
            return True
    return False


def test_g1_every_writable_kind_has_a_clean_builder() -> None:
    writable = sorted(s.kind for s in records.registered_kinds() if not s.reserved)
    assert sorted(BUILDERS) == writable


@pytest.mark.parametrize("kind", sorted(BUILDERS))
def test_g1_a_clean_record_of_each_kind_exports_and_keeps_its_typed_values(kind: str) -> None:
    spec = records.kind_spec(kind)
    assert spec is not None
    raw = BUILDERS[kind]()
    lines = export([raw])
    header, item = records.read_export(lines)
    assert header.withheld_records == () and header.unstripped == ()
    assert isinstance(item.record, records.DecodedRecord)
    kept = 0
    for pointer, value in _leaves(item.record.raw["payload"]):
        before = _at(raw["payload"], pointer)
        if before is _MISSING or _declared(spec, "/payload" + pointer):
            continue
        assert value == before, pointer
        kept += 1
    assert kept >= 5


def test_g1_a_reserved_kind_record_is_withheld() -> None:
    opaque = raw_of(make(labels={"status": "ok"}))
    opaque.update(kind="publication", payload_schema="publication/v1", payload={"p": "x"})
    opaque = seal(opaque)
    header, *items = records.read_export(export([opaque]))
    assert items == [] and header.withheld_records == (opaque["id"],)


# G2: one location rule, one caller each.

SRC = RECORDS.parent
_G2_DIRS = ("records", "_config_text", "reasons")


def _modules() -> Iterator[tuple[Path, ast.Module]]:
    for folder in _G2_DIRS:
        for path in sorted((SRC / folder).rglob("*.py")):
            yield path, ast.parse(path.read_text(encoding="utf-8"))


def _imports_urllib(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(
            a.name == "urllib" or a.name.startswith("urllib.") for a in node.names
        ):
            return True
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "urllib":
            return True
        if isinstance(node, ast.Call) and any(
            isinstance(a, ast.Constant) and str(a.value).split(".")[0] == "urllib"
            for a in node.args
        ):
            return True
    return False


def _function(tree: ast.AST, name: str) -> ast.FunctionDef:
    found = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(found) == 1, name
    return found[0]


def _calls(node: ast.AST, name: str) -> bool:
    return any(
        isinstance(n, ast.Call)
        and (
            (isinstance(n.func, ast.Name) and n.func.id == name)
            or (isinstance(n.func, ast.Attribute) and n.func.attr == name)
        )
        for n in ast.walk(node)
    )


def _names(node: ast.AST) -> set[str]:
    return {
        n.id if isinstance(n, ast.Name) else n.attr
        for n in ast.walk(node)
        if isinstance(n, (ast.Name, ast.Attribute))
    }


def test_g2_the_url_test_is_gone_and_nothing_decodes_a_location() -> None:
    for path, tree in _modules():
        assert "_is_url" not in _names(tree), path
        assert not any(
            isinstance(n, ast.FunctionDef) and n.name == "_is_url" for n in ast.walk(tree)
        ), path
        assert not _imports_urllib(tree), path


@pytest.mark.parametrize(
    "source", ["import urllib.parse", "from urllib.parse import unquote", "import urllib as u"]
)
def test_g2_the_urllib_scan_catches_each_import_spelling(source: str) -> None:
    assert _imports_urllib(ast.parse(source))


def test_g2_the_basename_is_taken_only_after_the_local_check() -> None:
    """The rule is `recorded_location`: `export_name` only delegates, and the split into a file
    name comes after the `is_remote` test in that one function."""
    rules = ast.parse((RECORDS / "_export_rules.py").read_text(encoding="utf-8"))
    assert _calls(_function(rules, "export_name"), "recorded_location")
    rule = _function(
        ast.parse((SRC / "run_result" / "_location.py").read_text(encoding="utf-8")),
        "recorded_location",
    )
    checks = [
        n.lineno for n in ast.walk(rule) if isinstance(n, ast.Call) and _calls(n, "is_remote")
    ]
    splits = [n.lineno for n in ast.walk(rule) if isinstance(n, ast.Call) and _is_split(n)]
    assert checks and splits and min(checks) < min(splits)
    for path, other in _modules():
        assert "_file_name" not in _names(other), path


def _is_split(call: ast.Call) -> bool:
    return isinstance(call.func, ast.Attribute) and call.func.attr == "split"


def test_g2_strip_runs_the_declared_pass_and_member_uses_the_rule() -> None:
    export_tree = ast.parse((RECORDS / "_export.py").read_text(encoding="utf-8"))
    assert _calls(_function(export_tree, "_strip"), "declared_pass")
    refusal = ast.parse((SRC / "_config_text" / "_refusal.py").read_text(encoding="utf-8"))
    member = next(
        n for n in ast.walk(refusal) if isinstance(n, ast.ClassDef) and n.name == "Member"
    )
    assert _calls(_function(member, "shown"), "is_remote")


# G3: every loose name or path type sits at a declared position.

_LOOSE = (Name, RelPath, RunRelPath)


def _hints(model: type[BaseModel]) -> dict[str, Any]:
    hints: dict[str, Any] = {}
    for cls in reversed(model.__mro__):
        if isinstance(cls, type) and issubclass(cls, BaseModel) and cls is not BaseModel:
            hints.update(inspect.get_annotations(cls, eval_str=True))
    return {k: v for k, v in hints.items() if k in model.model_fields}


def _positions(tp: Any, pointer: str, seen: frozenset[type] = frozenset()) -> Iterator[str]:
    if any(tp == loose for loose in _LOOSE):
        yield pointer
        return
    origin, args = get_origin(tp), get_args(tp)
    if origin is Annotated:
        yield from _positions(args[0], pointer, seen)
    elif origin in (Union, UnionType):
        for arg in args:
            yield from _positions(arg, pointer, seen)
    elif origin in (tuple, list, set, frozenset):
        for arg in args:
            if arg is not Ellipsis:
                yield from _positions(arg, f"{pointer}/*", seen)
    elif origin is dict:
        yield from _positions(args[0], f"{pointer}/~keys", seen)
        yield from _positions(args[1], f"{pointer}/*", seen)
    elif isinstance(tp, type) and issubclass(tp, BaseModel) and tp not in seen:
        for name, hint in _hints(tp).items():
            key = tp.model_fields[name].alias or name
            yield from _positions(hint, f"{pointer}/{key}", seen | {tp})


def _undeclared(model: type[BaseModel], declared: set[str]) -> list[str]:
    return sorted(set(_positions(model, "/payload")) - declared)


@pytest.mark.parametrize("kind", sorted(BUILDERS))
def test_g3_every_loose_name_or_path_position_is_declared(kind: str) -> None:
    spec = records.kind_spec(kind)
    assert spec is not None and spec.write_model is not None
    declared = {*spec.path_fields, *spec.name_fields, *spec.locator_fields}
    assert _undeclared(spec.write_model, declared) == []


class _Seeded(BaseModel):
    label: Name
    counts: dict[Name, int]
    nested: tuple[_SeededInner, ...]


class _SeededInner(BaseModel):
    path: RelPath | None


_Seeded.model_rebuild()


def test_g3_the_walk_finds_an_undeclared_name_key_and_nested_path() -> None:
    assert _undeclared(_Seeded, set()) == [
        "/payload/counts/~keys",
        "/payload/label",
        "/payload/nested/*/path",
    ]
    assert _undeclared(_Seeded, {"/payload/label", "/payload/nested/*/path"}) == [
        "/payload/counts/~keys"
    ]


def test_g3_finds_evidence_positions() -> None:
    found = set(_positions(EvidencePayload, "/payload"))
    assert {"/payload/warnings/*/column", "/payload/row_counts/~keys"} <= found
