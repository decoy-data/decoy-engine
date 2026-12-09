"""F31 AE1c2 AT-D: a wrapped literal changes no message and leaves no safe text in an attribute.

One check runs over every class with a ``done`` row (derived from the codemod, so the list cannot
fall behind the tree) and every builder in ``BUILDERS``. It runs with the strict switch on and off.
"""

from __future__ import annotations

import importlib
import importlib.util
import pickle
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType

import pytest

from decoy_engine import _safe_text
from decoy_engine._error_base import DecoyError, safe_text_of
from decoy_engine._safe_text import WITHHELD, SafeText
from decoy_engine.reason_adapter import reason_from_exception
from decoy_engine.safe_output import render_failure, safe_reason_summary
from decoy_engine.safe_output._render import _GENERIC_REASONS
from tests.sentry.safe_output._error_literal_sets import CONTROLLED_CLASSES

ROOT = Path(__file__).resolve().parents[3]
SRC_ROOT = ROOT / "src" / "decoy_engine"
LITERAL = "control literal"

Builder = Callable[[], BaseException]

# One builder per class in CONTROLLED_CLASSES. Empty: no shaped class is wrapped in 1.0.
BUILDERS: dict[str, Builder] = {}


def _load_tool() -> ModuleType:
    path = ROOT / "scripts" / "dev" / "codemods" / "safe_text_const.py"
    spec = importlib.util.spec_from_file_location("safe_text_const_ae1c2_d", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TOOL = _load_tool()


@pytest.fixture(params=["strict", "production"])
def mode(request: pytest.FixtureRequest) -> Iterator[str]:
    previous = _safe_text._set_strict(request.param == "strict")
    yield request.param
    _safe_text._set_strict(previous)


def _made() -> SafeText:
    text = SafeText.const("control literal")
    assert type(text) is SafeText
    return text


def _find_class(name: str) -> type[BaseException]:
    """The class `name`, found by the file that defines it at the top level."""
    pattern = re.compile(rf"^class {re.escape(name)}\b", re.MULTILINE)
    homes = [
        p for p in sorted(SRC_ROOT.rglob("*.py")) if pattern.search(p.read_text(encoding="utf-8"))
    ]
    assert len(homes) == 1, f"{name}: {len(homes)} definitions"
    rel = homes[0].relative_to(SRC_ROOT.parent).with_suffix("")
    parts = rel.parts[:-1] if rel.parts[-1] == "__init__" else rel.parts
    cls = getattr(importlib.import_module(".".join(parts)), name)
    assert isinstance(cls, type) and issubclass(cls, BaseException)
    return cls


def done_classes() -> list[str]:
    rows, _ = TOOL.classify(SRC_ROOT, None)
    return sorted({r.split(" ")[2] for r in rows if r.startswith("done ")})


def _builder(cls: type[BaseException]) -> Builder:
    return lambda: cls(_made())


def joined_cases(done: list[str], builders: dict[str, Builder]) -> dict[str, Builder]:
    """Every `done` class built as ``cls(text)``, plus every registered builder."""
    cases: dict[str, Builder] = {}
    for name in done:
        cls = _find_class(name)
        cases[name] = _builder(cls)
    cases.update(builders)
    return cases


def _expected_render(exc: BaseException) -> str:
    record = reason_from_exception(exc)
    if (record.namespace, record.code) not in _GENERIC_REASONS:
        summary = safe_reason_summary(record.namespace, record.code)
        if summary is not None:
            return str(summary)
    return LITERAL


def _check_text(exc: BaseException) -> None:
    assert str(exc) == LITERAL
    assert exc.args == (LITERAL,)
    assert type(exc.args[0]) is str
    stored = safe_text_of(exc)
    assert type(stored) is SafeText
    assert str(stored) == LITERAL


def check_control(exc: BaseException) -> None:
    """Assertions 1 to 5 of the plan, section 4.4."""
    _check_text(exc)  # 1 and 2
    rendered = render_failure(exc)  # 3
    assert type(rendered) is SafeText
    assert str(rendered) == _expected_render(exc)
    _check_text(pickle.loads(pickle.dumps(exc)))  # noqa: S301  # 4
    for attr, value in vars(exc).items():  # 5
        if attr == "_safe_text":
            continue
        assert type(value) is not SafeText and value is not WITHHELD, (
            f"attribute {attr} holds safe text"
        )


def test_the_builder_table_equals_the_controlled_set() -> None:
    assert set(BUILDERS) == set(CONTROLLED_CLASSES)


def test_there_are_at_least_ten_converted_classes() -> None:
    assert len(done_classes()) >= 10


def test_a_shaped_class_with_a_done_row_has_a_builder() -> None:
    table = TOOL.class_table(SRC_ROOT)
    bare = [n for n in done_classes() if TOOL._kind(n, table) == "shaped" and n not in BUILDERS]
    assert bare == []


def test_every_converted_class_keeps_its_message_and_attributes(mode: str) -> None:
    cases = joined_cases(done_classes(), BUILDERS)
    assert len(cases) >= 10
    for name, build in cases.items():
        try:
            check_control(build())
        except AssertionError as exc:  # name the class, keep the cause
            raise AssertionError(f"{name}: {exc}") from exc


# Seeded cases.
class _SeedKeywordError(DecoyError):
    """A passing control: stores ``message`` as a plain string."""

    def __init__(self, message: object) -> None:
        self.message = str(message)
        super().__init__(message)


def _seed() -> _SeedKeywordError:
    return _SeedKeywordError(message=_made())


def test_seeded_keyword_case_passes_then_fails_on_assertion_5(mode: str) -> None:
    exc = _seed()
    check_control(exc)
    exc.message = _made()  # type: ignore[assignment]
    with pytest.raises(AssertionError, match="attribute message holds safe text"):
        check_control(exc)


def test_a_registered_builder_joins_without_a_done_row() -> None:
    cases = joined_cases([], {"_SeedKeywordError": _seed})
    assert list(cases) == ["_SeedKeywordError"]
    assert joined_cases(done_classes(), {"_SeedKeywordError": _seed}).keys() >= {
        "_SeedKeywordError"
    }
