"""Code health may not get worse: functions over 100 lines, parameter lists over 12, files over 600.

The baseline `tests/sentry/baselines/code-health.json` lists what is over a limit today. Growth over
a `max` fails at once. A function, parameter list or file that is new and over a limit fails. An
entry that is within its limit now fails ("delete this entry"), and so does a number far below its
`max`, so the baseline can only shrink. A moved or renamed function keeps its entry: the ratchet
(`scripts/dev/ratchet_check.py`) pairs the lost and the grown key. The helper is
`scripts/dev/code_health.py`.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

try:
    from tests.sentry._allowlist import load_allowlist
except ImportError:
    from tests.sentry._ratchet import load_allowlist

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "code_health", ROOT / "scripts" / "dev" / "code_health.py"
)
assert _spec and _spec.loader
health = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(health)


def _function(lines: int, params: int = 1, name: str = "f") -> str:
    args = ", ".join(f"a{i}" for i in range(params))
    return f"def {name}({args}):\n" + "    x = 1\n" * (lines - 1) + "\n"


def test_code_health_does_not_get_worse() -> None:
    baseline = {k: int(v["max"]) for k, v in load_allowlist("code-health").items()}
    assert health.findings(health.measure_tree(ROOT), baseline) == []


def test_every_entry_has_a_number_over_its_limit() -> None:
    for key, entry in load_allowlist("code-health").items():
        assert int(entry["max"]) > health.LIMITS[key.rsplit("::", 1)[1]], key


def test_a_new_function_over_100_lines_fails() -> None:
    live = health.measure_source(_function(101), "src/a.py")
    assert live == {"src/a.py::f::lines": 101}
    [finding] = health.findings(live, {})
    assert "not in the baseline" in finding and "named helper" in finding


def test_a_function_of_exactly_100_lines_passes() -> None:
    assert health.measure_source(_function(100), "src/a.py") == {}


def test_a_new_parameter_list_over_12_fails() -> None:
    live = health.measure_source(_function(3, params=13), "src/a.py")
    assert live == {"src/a.py::f::params": 13}
    assert health.findings(live, {})


def test_a_method_is_named_with_its_class() -> None:
    source = "class C:\n    " + _function(101, name="m").replace("\n", "\n    ")
    assert list(health.measure_source(source, "src/a.py")) == ["src/a.py::C.m::lines"]


def test_a_new_file_over_600_lines_fails() -> None:
    live = health.measure_source("x = 1\n" * 601, "src/a.py")
    assert live == {"src/a.py::None::file-lines": 601}
    assert health.findings(live, {})


def test_a_baselined_function_one_line_longer_fails() -> None:
    assert health.findings({"src/a.py::f::lines": 121}, {"src/a.py::f::lines": 120})


def test_a_baselined_function_with_one_more_parameter_fails() -> None:
    assert health.findings({"src/a.py::f::params": 15}, {"src/a.py::f::params": 14})


def test_a_baselined_file_that_grows_fails() -> None:
    assert health.findings({"src/a.py::None::file-lines": 701}, {"src/a.py::None::file-lines": 700})


def test_a_function_that_stays_or_shrinks_a_little_passes() -> None:
    key = "src/a.py::f::lines"
    assert health.findings({key: 120}, {key: 120}) == []
    assert health.findings({key: 111}, {key: 120}) == []


def test_a_function_that_shrank_ten_lines_must_lower_its_max() -> None:
    key = "src/a.py::f::lines"
    [finding] = health.findings({key: 110}, {key: 120})
    assert "Set max to 110" in finding


def test_one_parameter_fewer_must_lower_the_max_and_fifty_file_lines_must_too() -> None:
    assert health.findings({"src/a.py::f::params": 13}, {"src/a.py::f::params": 14})
    assert health.findings({"src/a.py::None::file-lines": 650}, {"src/a.py::None::file-lines": 700})
    assert (
        health.findings({"src/a.py::None::file-lines": 651}, {"src/a.py::None::file-lines": 700})
        == []
    )


def test_an_entry_for_a_function_within_its_limit_fails() -> None:
    [finding] = health.findings({}, {"src/a.py::f::lines": 120})
    assert "Delete the entry" in finding and "renamed" in finding


def test_a_moved_function_with_its_entry_under_the_old_key_fails() -> None:
    live = {"src/b.py::f::lines": 120}
    baseline = {"src/a.py::f::lines": 120}
    assert len(health.findings(live, baseline)) == 2


def test_the_same_function_under_a_renamed_key_passes() -> None:
    assert health.findings({"src/b.py::f::lines": 120}, {"src/b.py::f::lines": 120}) == []


def test_write_lowers_a_max_and_drops_an_entry_but_adds_none(tmp_path: Path) -> None:
    (tmp_path / "tests/sentry/baselines").mkdir(parents=True)
    path = tmp_path / health.BASELINE
    path.write_text(
        '{"sentry_id": "code-health", "created_in": "X", "entries": {'
        '"src/a.py::f::lines": {"reason": "r" , "max": 130}, "src/a.py::g::lines": {"reason": "r", "max": 120}}}',
        encoding="utf-8",
    )
    live = {"src/a.py::f::lines": 110, "src/a.py::h::lines": 150}
    assert health.write_baseline(tmp_path, live, record=False) == 1
    entries = health.read_baseline(tmp_path)
    assert list(entries) == ["src/a.py::f::lines"] and entries["src/a.py::f::lines"]["max"] == 110
    assert health.write_baseline(tmp_path, live, record=True) == 2
