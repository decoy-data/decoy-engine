"""Shared safe expression evaluator.

All user-supplied `formula` expressions in the engine route through
`safe_eval()` here, evaluated under simpleeval's restricted single-expression
sandbox -- NOT CPython `eval()`.

SEC.1 / C1 (2026-06-03): this module previously called
`eval(expr, {"__builtins__": {}}, locals)`. Emptying `__builtins__` is a known
non-boundary: `().__class__.__bases__[0].__subclasses__()` walks the object
graph to reach `os`/`subprocess`, so any formula author had remote code
execution. simpleeval closes the whole class by design -- it rejects
`_`-prefixed name/attribute access (so the dunder traversal cannot start),
the `.format`/`.format_map` format-string escape, module references in scope,
and any name not explicitly placed in scope. We do not roll our own AST
sandbox (the established-methodology rule): simpleeval is the ecosystem's
standard "safely evaluate one user-supplied expression" library, the same way
numexpr is the standard for vectorized expressions (used by derive/filter/when,
see below).

Two scope presets:

  MASK_GLOBALS   -- used by FormulaStrategy (mask side). Includes a safe `re`
                    proxy (see _SafeRe), common type coercions, numeric
                    helpers, and basic RNG. New callers should use
                    `make_mask_globals(rng)` to bind a per-formula Random
                    instance so two formula strategies in the same job do not
                    share module-global RNG state.
  BASE_GLOBALS   -- used by generation-side formula paths. The full generation
                    scope (faker helpers, hash, date utilities) lives in
                    ColumnGenerator._formula_scope and is passed as locals.

The pandas DataFrame.eval() used by derive.py is intentionally excluded: it
runs the pandas/NumPy expression engine, not this evaluator, and has a distinct
security profile owned by the derive op directly.
"""

from __future__ import annotations

import ast
import random as _random
import re as _re
import unicodedata
from collections.abc import Mapping
from typing import Any

from simpleeval import EvalWithCompoundTypes


class _SafeRe:
    """A non-module proxy exposing `re`'s safe public API.

    simpleeval refuses to reference a *module* in scope (a module is an
    attribute-access escape surface), so we cannot hand it the real `re`
    module. This proxy is an ordinary object exposing the regex functions and
    flag constants that formulas use, with identical `re.sub(...)` /
    `re.search(...)` spelling. simpleeval still blocks `_`-prefixed access on
    it, so the proxy is not a path back to the module or its internals.
    """

    sub = staticmethod(_re.sub)
    subn = staticmethod(_re.subn)
    search = staticmethod(_re.search)
    match = staticmethod(_re.match)
    fullmatch = staticmethod(_re.fullmatch)
    findall = staticmethod(_re.findall)
    finditer = staticmethod(_re.finditer)
    split = staticmethod(_re.split)
    compile = staticmethod(_re.compile)
    escape = staticmethod(_re.escape)
    # Flag constants (both short and long spellings, mirroring `re`).
    I = IGNORECASE = _re.IGNORECASE  # noqa: E741 - mirrors re.I flag name
    M = MULTILINE = _re.MULTILINE
    S = DOTALL = _re.DOTALL
    X = VERBOSE = _re.VERBOSE
    A = ASCII = _re.ASCII


_SAFE_RE = _SafeRe()

# The "__builtins__": {} entries are vestigial: simpleeval never exposes
# builtins, and safe_eval drops the key before evaluating. They are kept so the
# dict shape stays byte-identical for existing make_mask_globals callers.
BASE_GLOBALS: dict[str, Any] = {"__builtins__": {}}

MASK_GLOBALS: dict[str, Any] = {
    "__builtins__": {},
    "re": _SAFE_RE,
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
    "len": len,
    "round": round,
    "abs": abs,
    "min": min,
    "max": max,
    # F16a (2026-06-26): the RNG bindings (randint/choice/random) are deliberately
    # NOT in the base scope. They are added ONLY by make_mask_globals(rng), bound
    # to a per-formula isolated Random. Binding them here to module-global _random
    # was a shared-state footgun: two formula strategies in the same job shared
    # process-global random state, so column B's output depended on column A's
    # execution order and the stream was non-deterministic across runs. Evaluating
    # a formula that calls randint/choice/random against the bare MASK_GLOBALS now
    # raises (the name is undefined) instead of silently sharing state; the only
    # supported RNG path is make_mask_globals.
}


# The names `make_mask_globals` binds to the row's Random. One tuple feeds the scope factory and
# `formula_draws`, so the classifier and the handler cannot disagree on what draws.
MASK_DRAW_NAMES: tuple[str, ...] = ("randint", "choice", "random", "gauss")


def make_mask_globals(rng: _random.Random) -> dict[str, Any]:
    """QA-1 M21 (2026-06-01): construct a MASK_GLOBALS scope whose RNG bindings
    target the passed-in Random instance.

    The mask-side FormulaStrategy should construct a per-formula
    `random.Random(formula_seed)` and pass it to this factory. The returned
    dict is `MASK_GLOBALS` PLUS four RNG bindings (randint/choice/random/gauss)
    bound to the passed-in instance. The bare `MASK_GLOBALS` no longer carries
    them (F16a), so this factory is the only path that exposes RNG to a formula.

    `gauss` is included for parity with the generation-side `_formula_scope`
    (which also binds gauss to the per-row rng). Mask formulas that need a
    normal-distribution draw can call `gauss(mu, sigma)` via this scope.
    """
    scope = dict(MASK_GLOBALS)
    for name in MASK_DRAW_NAMES:
        scope[name] = getattr(rng, name)
    return scope


def formula_may_draw(text: str) -> bool:
    """False when *text* cannot name a draw function, so a keyed-ness check can skip the parse.

    An identifier is a substring of its source text; Python folds identifiers with NFKC, so the
    text is folded the same way. True only says a name appears somewhere (a string, a comment);
    `formula_draws` on the parsed tree decides."""
    folded = unicodedata.normalize("NFKC", text)
    return any(name in folded for name in MASK_DRAW_NAMES)


def formula_draws(tree: ast.Expression) -> bool:
    """True when the tree names a draw function (`MASK_DRAW_NAMES`).

    Pass the tree `parse_formula` returns: it holds the one statement that runs."""
    return any(isinstance(n, ast.Name) and n.id in MASK_DRAW_NAMES for n in ast.walk(tree))


def formula_config_draws(config: object) -> bool:
    """True when `config` is a mapping whose `formula` is a parseable text that names a draw.

    The one classifier of a drawing formula rule: the secret walk, the exact-int source check and
    the namespace stamp all read it."""
    if not isinstance(config, Mapping):
        return False
    text = config.get("formula")
    if not isinstance(text, str) or not formula_may_draw(text):
        return False
    tree = parse_formula(text)
    return tree is not None and formula_draws(tree)


def safe_eval(
    expr: str,
    globals_: dict[str, Any],
    locals_: dict[str, Any],
    *,
    previously_parsed: ast.expr | None = None,
) -> Any:
    """Evaluate *expr* under the given scope in simpleeval's restricted sandbox.

    *globals_* should be ``MASK_GLOBALS`` / ``BASE_GLOBALS`` (or a
    ``make_mask_globals`` result). The scope's callables become simpleeval
    ``functions`` (callable by bare name, e.g. ``str(...)``, ``randint(...)``)
    and the whole scope becomes ``names`` (referenceable operands, e.g.
    ``value``, the ``re`` proxy). The literal ``"__builtins__"`` entry is
    dropped (simpleeval never exposes builtins).

    Attribute access on operand values is permitted (``value.upper()``,
    ``re.search(...).group()``), but simpleeval blocks ``_``/``func_``-prefixed
    access, the ``.format`` family, module references, and any name not in
    scope -- which is what closes the former ``eval()`` RCE while preserving the
    formula surface. A malformed expression still raises ``SyntaxError`` (via
    ``ast.parse``); a blocked or undefined name raises a simpleeval
    ``InvalidExpression`` subclass.

    *previously_parsed* is the ``body`` of a ``parse_formula`` tree for the same *expr*; a caller
    that runs one formula on many rows parses once and passes it, so no row parses again.
    """
    scope = {k: v for k, v in globals_.items() if k != "__builtins__"}
    scope.update(locals_)
    functions = {k: v for k, v in scope.items() if callable(v)}
    return EvalWithCompoundTypes(names=scope, functions=functions).eval(
        expr, previously_parsed=previously_parsed
    )


# ---- admissibility ------------------------------------------------------------------------------
#
# simpleeval parses any Python expression and only refuses a node type when it reaches it at
# run time, so a lambda or a walrus used to compile and then generate a column of nulls. The
# check below reads the evaluator's own dispatch table (``nodes``) and operator table, so it
# cannot drift from what ``safe_eval`` can run. Config and plan validation both call it.

_probe = EvalWithCompoundTypes(names={}, functions={})
# Node types simpleeval dispatches on. Frozen at import: the instance is only a way to read them.
EVALUATED_NODE_TYPES: frozenset[type] = frozenset(_probe.nodes)
EVALUATED_OPERATOR_TYPES: frozenset[type] = frozenset(_probe.operators)
del _probe

# Nodes the evaluator never dispatches on but reaches through a parent that it does handle:
# the parse root, load/store contexts, the and/or marker of a BoolOp, and the clauses of a
# comprehension.
_STRUCTURAL = (ast.Expression, ast.expr_context, ast.And, ast.Or, ast.comprehension)


def formula_is_evaluable(tree: ast.AST) -> bool:
    """True when ``safe_eval`` can run every node of *tree* (an ``ast.parse(..., "eval")`` result).

    A node outside the evaluator's dispatch table (lambda, walrus, set comprehension, await,
    ...) is refused, as are the cases the evaluator handles only in one position: ``*x`` inside
    a list display, a call through a name or attribute, and ``f(**x)``.
    """
    starred_ok: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.List):
            starred_ok |= {id(e) for e in node.elts if isinstance(e, ast.Starred)}
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, (ast.Name, ast.Attribute)):
                return False
        elif isinstance(node, ast.keyword) and node.arg is None:
            return False
    for node in ast.walk(tree):
        kind = type(node)
        if isinstance(node, ast.Starred):
            if id(node) not in starred_ok:
                return False
        elif isinstance(node, (ast.operator, ast.unaryop, ast.cmpop)):
            if kind not in EVALUATED_OPERATOR_TYPES:
                return False
        elif kind not in EVALUATED_NODE_TYPES and not isinstance(node, _STRUCTURAL):
            return False
    return True


def parse_formula(text: str) -> ast.Expression | None:
    """Parse *text* the way ``safe_eval`` always has; the tree, or None when it cannot run.

    The one parser every formula check and the mask handler share. ``safe_eval`` hands simpleeval
    the stripped text, which simpleeval parses as a module and evaluates by its first statement,
    so a trailing ``;`` or a second statement behind one works today and must keep working. This
    does the same and wraps that first statement as an ``ast.Expression`` that
    ``formula_is_evaluable`` accepts only when the evaluator can run every node. It checks syntax
    and evaluability only. Run it with ``safe_eval(..., previously_parsed=tree.body)``.
    """
    try:
        module = ast.parse(text.strip())
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    if not module.body:
        return None
    first = module.body[0]
    # simpleeval dispatches on the node type, so a first statement it can run (such as an
    # assignment) rides in the Expression the same way a plain expression does.
    body: Any = first.value if isinstance(first, ast.Expr) else first
    tree = ast.Expression(body=body)
    return tree if formula_is_evaluable(tree) else None
