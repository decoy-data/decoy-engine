"""Code health may not get worse: functions over 100 lines and parameter lists over 12.

The baseline `tests/sentry/baselines/code-health.json` lists what is over a limit today. Growth over
a `max` fails at once. A function or parameter list that is new and over a limit fails. An
entry that is within its limit now fails ("delete this entry"), and so does a number far below its
`max`, so the baseline can only shrink. A moved or renamed function keeps its entry: the ratchet
(`scripts/dev/ratchet_check.py`) pairs the lost and the grown key. File size has its own sentry
(`test_module_size.py`). The helper is `scripts/dev/code_health.py`.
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


def test_a_baselined_function_one_line_longer_fails() -> None:
    assert health.findings({"src/a.py::f::lines": 121}, {"src/a.py::f::lines": 120})


def test_a_baselined_function_with_one_more_parameter_fails() -> None:
    assert health.findings({"src/a.py::f::params": 15}, {"src/a.py::f::params": 14})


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


def test_a_second_definition_of_one_name_has_its_own_key() -> None:
    source = _function(120) + _function(110)
    assert health.measure_source(source, "src/a.py") == {
        "src/a.py::f::lines": 120,
        "src/a.py::f#2::lines": 110,
    }


def test_a_second_long_definition_in_the_other_arm_of_an_if_fails() -> None:
    source = (
        "if X:\n"
        + _function(120).replace("\n", "\n    ")
        + "else:\n    "
        + _function(110).replace("\n", "\n    ")
    )
    live = health.measure_source(source, "src/a.py")
    findings = health.findings(live, {"src/a.py::f::lines": 120})
    assert len(findings) == 1 and "f#2" in findings[0]


def test_a_nested_function_is_named_inside_its_parent() -> None:
    source = "def outer():\n    " + _function(101, name="inner").replace("\n", "\n    ")
    assert list(health.measure_source(source, "src/a.py")) == ["src/a.py::outer.inner::lines"]


def test_a_file_with_a_byte_order_mark_is_measured(tmp_path: Path) -> None:
    import subprocess

    (tmp_path / "src").mkdir()
    (tmp_path / "src/a.py").write_bytes(b"\xef\xbb\xbf" + _function(101).encode())
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)  # noqa: S603, S607
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)  # noqa: S603, S607
    assert health.measure_tree(tmp_path) == {"src/a.py::f::lines": 101}


def test_a_file_that_does_not_parse_fails(tmp_path: Path) -> None:
    import subprocess

    import pytest

    (tmp_path / "src").mkdir()
    (tmp_path / "src/a.py").write_text("def f(:\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)  # noqa: S603, S607
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)  # noqa: S603, S607
    with pytest.raises(SyntaxError, match=r"src/a\.py cannot be parsed"):
        health.measure_tree(tmp_path)


def test_write_keeps_a_move_declaration_and_an_entry_that_is_not_due(tmp_path: Path) -> None:
    (tmp_path / "tests/sentry/baselines").mkdir(parents=True)
    path = tmp_path / health.BASELINE
    path.write_text(
        '{"sentry_id": "code-health", "created_in": "X", "moved_from": {"src/b.py::f::lines": "src/a.py::f::lines"},'
        ' "entries": {"src/a.py::f::lines": {"reason": "r", "max": 125},'
        ' "src/a.py::g::lines": {"reason": "r", "max": 140}}}',
        encoding="utf-8",
    )
    live = {"src/a.py::f::lines": 120, "src/a.py::g::lines": 120}
    health.write_baseline(tmp_path, live, record=False)
    doc = __import__("json").loads(path.read_text(encoding="utf-8"))
    assert doc["moved_from"] == {"src/b.py::f::lines": "src/a.py::f::lines"}
    assert doc["entries"]["src/a.py::f::lines"]["max"] == 125  # 5 below max: not due
    assert doc["entries"]["src/a.py::g::lines"]["max"] == 120  # 20 below max: due


def test_a_baseline_with_conflict_markers_says_what_to_do(tmp_path: Path) -> None:
    import pytest

    (tmp_path / "tests/sentry/baselines").mkdir(parents=True)
    (tmp_path / health.BASELINE).write_text(
        "<<<<<<< ours\n{}\n=======\n{}\n>>>>>>> theirs\n", encoding="utf-8"
    )
    with pytest.raises(SystemExit, match="take the larger number"):
        health.write_baseline(tmp_path, {}, record=False)
