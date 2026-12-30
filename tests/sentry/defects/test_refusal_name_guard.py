"""Every `ConfigRuleError` and `PipelineConfigError` message renders its names through the name
policy, or interpolates only what is known to hold none."""

from __future__ import annotations

import ast

import pytest

from tests.sentry.defects.test_validation_sites import (
    _RENDERERS,
    SRC,
    _interpolated,
    _last_name,
    _rule_error_names,
)

# Interpolated expressions that hold no name. A new entry needs its reason.
_NOT_NAMES = {
    "self.format": "a Literal of the engine",
    "column.start": "an int",
    "sorted(_WIRED_TRIGGERS)": "engine constants",
}
# Locals that hold no name, each with what it must be bound to: the name alone proves nothing.
_PRODUCED = {
    "problem": "csv_dialect_problem",  # a fixed dialect phrase
    "width": "len",
}
_UNASSIGNED = frozenset({"position", "label"})  # a count, a generated key label
_NUMBERS = frozenset({"prev_end"})  # an int, or a sum of the layout's ints


class _Scope:
    """What the statements of one function bind, append to and loop over."""

    def __init__(self, nodes: list[ast.AST]) -> None:
        self.binds: dict[str, list[ast.expr]] = {}
        self.appends: dict[str, list[ast.expr]] = {}
        self.mutated: set[str] = set()
        self.words: set[str] = set()
        for node in nodes:
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name):
                        self.binds.setdefault(target.id, []).append(node.value)
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                self.mutated.add(node.target.id)
            elif isinstance(node, ast.arg) and node.annotation is not None:
                if ast.unparse(node.annotation).startswith("Literal["):
                    self.words.add(node.arg)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner = node.func.value
                if isinstance(owner, ast.Name) and node.func.attr == "append":
                    self.appends.setdefault(owner.id, []).append(node.args[0])
                elif isinstance(owner, ast.Name) and node.func.attr in ("extend", "insert"):
                    self.mutated.add(owner.id)

    def harmless(self, part: ast.expr) -> bool:
        """Whether `part` holds no name, or only names that were rendered."""
        if ast.unparse(part) in _NOT_NAMES:
            return True
        if isinstance(part, ast.Constant):
            return True
        if isinstance(part, ast.Call):
            return self._rendered_call(part)
        if not isinstance(part, ast.Name):
            return False
        bound = self.binds.get(part.id, [])
        if part.id.isupper():
            return not bound  # a module constant
        if part.id in _UNASSIGNED:
            return not bound  # a loop variable or an argument, never text built here
        if part.id in self.words:
            return not bound
        if part.id in _PRODUCED:
            made = _PRODUCED[part.id]
            return bool(bound) and all(
                isinstance(v, ast.Call) and _last_name(v.func) == made for v in bound
            )
        if part.id in _NUMBERS:
            return bool(bound) and all(isinstance(v, (ast.Constant, ast.BinOp)) for v in bound)
        return bool(bound) and all(self.harmless(value) for value in bound)

    def _rendered_call(self, call: ast.Call) -> bool:
        if _last_name(call.func) in _RENDERERS:
            return True
        if not isinstance(call.func, ast.Attribute) or call.func.attr != "join" or not call.args:
            return False
        if not self.harmless(call.func.value):  # the separator is in the message too
            return False
        joined = call.args[0]
        if isinstance(joined, ast.Call) and _last_name(joined.func) == "map":
            return _last_name(joined.args[0]) in _RENDERERS
        if not isinstance(joined, ast.Name) or joined.id in self.mutated:
            return False
        made = self.binds.get(joined.id, [])  # none: a parameter, with elements of its own
        empty = bool(made) and all(ast.unparse(v) == "[]" for v in made)
        parts = self.appends.get(joined.id, [])
        return (
            empty
            and bool(parts)
            and all(self.harmless(piece) for part in parts for piece in _interpolated(part))
        )


def _literal_parameters(function: ast.FunctionDef, tree: ast.Module) -> set[str]:
    """The parameters of `function` that every call in the module gives a written word."""
    calls = [
        n for n in ast.walk(tree) if isinstance(n, ast.Call) and _last_name(n.func) == function.name
    ]
    return {
        parameter.arg
        for at, parameter in enumerate(function.args.args)
        if calls
        and all(
            len(c.args) > at
            and isinstance(c.args[at], ast.Constant)
            and isinstance(c.args[at].value, str)
            for c in calls
        )
    }


def unrendered_names(source: str) -> list[str]:
    """Each interpolated part of a `ConfigRuleError` or `PipelineConfigError` message, given by
    position or as `message=`, that is neither rendered through the name policy nor known to hold
    no name."""
    tree = ast.parse(source)
    refusals = _rule_error_names(tree) | {"PipelineConfigError"}
    found: list[str] = []
    every = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    nested = {id(c) for f in every for c in ast.walk(f) if c is not f}
    functions = [f for f in every if id(f) not in nested]  # a nested one is read with its own
    inside = {id(c) for f in functions for c in ast.walk(f)}
    for function in [*functions, None]:
        nodes = (
            list(ast.walk(function))
            if function
            else [n for n in ast.walk(tree) if id(n) not in inside]
        )
        scope = _Scope(nodes)
        if function:
            scope.words |= _literal_parameters(function, tree)
        for call in nodes:
            if not isinstance(call, ast.Call) or _last_name(call.func) not in refusals:
                continue
            messages = [*call.args[:1], *(k.value for k in call.keywords if k.arg == "message")]
            for message in messages:
                # A finished text passed by a local name is judged by what was bound to it.
                for part in _interpolated(message):
                    if not scope.harmless(part):
                        found.append(ast.unparse(part))
    return found


def test_every_refusal_message_renders_its_names() -> None:
    found = {
        path.relative_to(SRC).as_posix(): parts
        for path in sorted(SRC.rglob("*.py"))
        if (parts := unrendered_names(path.read_text(encoding="utf-8")))
    }
    assert found == {}, "render each name with name_repr, name_text or names_text"


@pytest.mark.parametrize(
    "message",
    [
        "f'table {self.name!r} is wrong'",
        "f'table {table} is wrong'",
        "'table ' + name",
        "'table {} is wrong'.format(name)",
        "f\"cycle {' -> '.join(cycle)}\"",
        "message",
        "message=f'table {table} is wrong'",
        "message=text",
    ],
)
@pytest.mark.parametrize("refusal", ["ConfigRuleError", "PipelineConfigError"])
def test_the_guard_sees_an_unrendered_name(refusal: str, message: str) -> None:
    assert unrendered_names(f"def v(self):\n    raise {refusal}({message})\n")


@pytest.mark.parametrize(
    "body",
    [
        "raise ConfigRuleError(f'table {name_repr(self.name)} is wrong')",
        "raise PipelineConfigError(f'relationship {position} names {name_text(table)}')",
        "cycle = ' -> '.join(map(name_text, path))\n    raise ConfigRuleError(f'{cycle}')",
        "raise ConfigRuleError('fixed')",
    ],
)
def test_the_guard_accepts_a_rendered_name(body: str) -> None:
    assert unrendered_names(f"def v(self):\n    {body}\n") == []


@pytest.mark.parametrize(
    "body",
    [
        # a listed local that was given finished text
        "problem = f'table {table}'\n    raise ConfigRuleError(f'source: {problem}')",
        "width = name\n    raise ConfigRuleError(f'length {width}')",
        "raise ConfigRuleError(f'source: {problem}')",
        "position = str(name)\n    raise ConfigRuleError(f'entry {position}')",
        # a joined list with an unrendered part, or one that is filled elsewhere
        "parts = []\n    parts.append(f'table {name}')\n    raise PipelineConfigError('; '.join(parts))",
        "parts = []\n    parts.extend(names)\n    raise PipelineConfigError('; '.join(parts))",
        "parts = list(names)\n    raise PipelineConfigError('x: ' + '; '.join(parts))",
        # an unrendered separator, and a list that arrived with elements already in it
        "parts = []\n    parts.append('a')\n    raise PipelineConfigError(name.join(parts))",
        "raise PipelineConfigError(f'{name}, '.join(map(name_text, names)))",
        "parts.append('a')\n    raise PipelineConfigError('; '.join(parts))",
    ],
)
def test_the_guard_does_not_trust_a_local_by_its_name(body: str) -> None:
    assert unrendered_names(f"def v(self):\n    {body}\n")


@pytest.mark.parametrize(
    "body",
    [
        "problem = csv_dialect_problem(self)\n    raise ConfigRuleError(f'source: {problem}')",
        "width = len(self.keys)\n    raise ConfigRuleError(f'length {width}')",
        "for position, raw in rows:\n        raise PipelineConfigError(f'entry {position}')",
        "parts = []\n    parts.append(f'missing: {names_text(missing)}')\n"
        "    raise PipelineConfigError('x: ' + '; '.join(parts))",
    ],
)
def test_the_guard_accepts_a_local_bound_to_something_safe(body: str) -> None:
    assert unrendered_names(f"def v(self):\n    {body}\n") == []


@pytest.mark.parametrize(("argument", "trusted"), [("'token'", True), ("name", False)])
def test_the_guard_trusts_a_parameter_only_when_every_caller_writes_it(
    argument: str, trusted: bool
) -> None:
    source = (
        "def check(kind):\n    def validate(v):\n        raise ConfigRuleError(f'not {kind}')\n"
        f"    return validate\nX = check({argument})\n"
    )
    assert (unrendered_names(source) == []) is trusted
