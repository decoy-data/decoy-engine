"""GEO-KEEP sentry: `kept_roles` in `generation/composite/_locality.py` is the one reader of `keep`.

A second reader that spells the key itself could disagree with the first on a malformed list
or an empty one. The scan walks the syntax tree of the modules that handle a composite group and
fails on the string constant `"keep"`, however it is used: a subscript, a `.get` argument, a
comparison or an assigned alias. `_locality.py` holds the key as `KEEP_KEY` and is the only
module that may.
"""

from __future__ import annotations

import ast

from tests.sentry.defects.value_keyed._modules import ROOT, expand

READERS = (
    "generation/composite/*.py",
    "execution/_strategies/_composite.py",
    "validation/post/_checks/_composite_coherence.py",
    "validation/post/_checks/_determinism_sample.py",
    "plan/checks/_composite_keep.py",
    "plan/column_access/_declarations.py",
)
OWNER = "generation/composite/_locality.py"


def keep_literals(source: str) -> list[int]:
    """Line numbers of the string constant `"keep"` in `source`."""
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant) and node.value == "keep"
    ]


def test_the_scan_sees_a_seeded_reader_in_every_spelling() -> None:
    assert keep_literals('cfg.get("keep")') == [1]
    assert keep_literals('cfg["keep"]') == [1]
    assert keep_literals('K = "keep"\ncfg[K]') == [1]
    assert keep_literals('if key == "keep":\n    pass') == [1]
    assert keep_literals('"""Keep the state."""\nkept_roles(cfg)') == []


def test_no_module_but_the_locality_owner_spells_the_keep_key() -> None:
    bad = {
        rel: lines
        for rel in expand(READERS)
        if rel != OWNER and (lines := keep_literals((ROOT / rel).read_text(encoding="utf-8")))
    }
    assert not bad, f"read keep through kept_roles: {bad}"


def test_the_owner_still_spells_the_key_once() -> None:
    assert len(keep_literals((ROOT / OWNER).read_text(encoding="utf-8"))) == 1
