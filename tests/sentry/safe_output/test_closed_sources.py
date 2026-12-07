"""F31 AE1b2 R2: only the two closed sources call ``from_closed_source``, and each is pinned.

The run-time gate in ``SafeText.from_closed_source`` refuses any other caller. This walk finds the
mistake before review: under ``src/`` the builder may appear only as a direct call inside a
function named in ``CLOSED_SOURCES`` (never in a nested function, lambda or comprehension, never
saved). Each key also carries a hash of its function, so an edit to a closed source is a new key
in ``closed-sources.json`` and the ratchet asks for an owner row. The key form is in
``_closed_scan.py``; the same committed baseline must pass on Python 3.10, 3.11 and 3.12.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from decoy_engine._safe_text import SafeText, _closed
from tests.sentry import _baseline_sources
from tests.sentry.safe_output import _closed_scan as scan

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
BASELINE = _baseline_sources.baseline_path("closed-sources")
MODULE = "decoy_engine.safe_output._closed_text"
LISTED = frozenset({f"{MODULE}:shown"})


def test_every_use_under_src_is_a_direct_call_in_a_closed_source() -> None:
    assert scan.tree_findings(SRC, _closed.CLOSED_SOURCES) == []


def test_the_sentry_names_a_real_builder() -> None:
    """A rename of the builder would silence the walk; this keeps it tied to the leaf."""
    assert callable(getattr(SafeText, scan.ATTR))


def test_each_key_names_one_module_level_function() -> None:
    for key in _closed.CLOSED_SOURCES:
        module, _, name = key.partition(":")
        path = scan.module_path(SRC, module)
        assert scan.key_for(path.read_text(encoding="utf-8"), key) is not None, key
        assert name.isidentifier()


def test_the_baseline_holds_exactly_the_live_keys() -> None:
    recorded = set(json.loads(BASELINE.read_text(encoding="utf-8"))["entries"])
    assert scan.live_keys(SRC, _closed.CLOSED_SOURCES) == recorded
    assert len(recorded) == 2


# Seeds. Each is a scratch module that must be a finding.
_HEAD = "from decoy_engine._safe_text import SafeText\n\n\n"


@pytest.mark.parametrize(
    "body",
    [
        "def other(t):\n    return SafeText.from_closed_source(t)",
        "def shown(t):\n    return (lambda: SafeText.from_closed_source(t))()",
        "def shown(t):\n    return [SafeText.from_closed_source(x) for x in t]",
        "def shown(t):\n    def inner():\n        return SafeText.from_closed_source(t)\n    return inner()",
        "def shown(t):\n    f = SafeText.from_closed_source\n    return f(t)",
        "class K:\n    def shown(self, t):\n        return SafeText.from_closed_source(t)",
        "x = SafeText.from_closed_source('a')",
    ],
    ids=["unlisted", "lambda", "comprehension", "nested", "saved", "method", "module-level"],
)
def test_a_misplaced_use_is_a_finding(body: str) -> None:
    assert scan.call_findings(_HEAD + body, MODULE, LISTED) != []


def test_a_direct_call_in_a_listed_function_is_clean() -> None:
    source = _HEAD + "def shown(t):\n    return SafeText.from_closed_source(t)\n"
    assert scan.call_findings(source, MODULE, LISTED) == []
    assert scan.call_findings(source, "decoy.elsewhere_fixture", LISTED) != []


def test_a_key_with_no_function_is_a_finding() -> None:
    assert scan.key_for("def other():\n    pass\n", f"{MODULE}:shown") is None
    twice = "def shown():\n    pass\n\n\nclass K:\n    def shown(self):\n        pass\n"
    assert scan.key_for(twice, f"{MODULE}:shown") is None
    assert scan.live_keys(SRC, {f"{MODULE}:missing_function"}) == set()


_BASE = '''
def shown(a, b=1):
    """Doc."""
    return SafeText.from_closed_source(a)
'''


def _key(source: str) -> str:
    made = scan.key_for(source, f"{MODULE}:shown")
    assert made is not None
    return made


@pytest.mark.parametrize(
    "edit",
    [
        ("b=1", "b=2"),
        ("def shown", "@decorate\ndef shown"),
        ("(a, b=1)", "(a, b=1, c=3)"),
        ("(a)", "(b)"),
        ("(a, b=1):", "(a, b=1) -> int:"),
    ],
    ids=["default", "decorator", "parameter", "body", "return-annotation"],
)
def test_an_edit_to_the_function_changes_its_key(edit: tuple[str, str]) -> None:
    assert _key(_BASE.replace(*edit)) != _key(_BASE)


def test_a_changed_docstring_keeps_the_key() -> None:
    assert _key(_BASE.replace("Doc.", "A different docstring.")) == _key(_BASE)
    assert _key(_BASE.replace('    """Doc."""\n', "")) == _key(_BASE)
