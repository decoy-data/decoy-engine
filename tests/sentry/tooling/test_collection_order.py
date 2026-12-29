"""A conftest's autouse fixture reaches every test of its folder, however the paths are given.

pytest 9.1.1 collects a folder again when a file that sits directly in it is named after a file of
one of its subfolders. The subfolder then gets a new node, and the autouse fixtures bound to the
first node no longer apply to it. tests/_collection_order.py sorts the arguments so that this order
cannot happen, and tests/_autouse_guard.py stops a run in which a fixture is missing anyway.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests._collection_order import ordered

ROOT = Path(__file__).resolve().parents[3]
GUARD = (
    "import pytest\nfrom tests._autouse_guard import check_autouse\n\n\n"
    "@pytest.hookimpl(tryfirst=True)\n"
    "def pytest_collection_modifyitems(config, items):\n    check_autouse(config, items)\n"
)
# Takes the fixture from test_b.py, so the guard is tested on any pytest version.
LOSE = (
    "import pytest\nfrom tests._autouse_guard import check_autouse\n\n\n"
    "@pytest.hookimpl(tryfirst=True)\n"
    "def pytest_collection_modifyitems(config, items):\n"
    "    for item in items:\n"
    "        if item.path.name == 'test_b.py':\n"
    "            item.fixturenames.remove('_strict')\n"
    "    check_autouse(config, items)\n"
)
LOST = "_strict of pkg/sub/conftest.py"
ORDER = "from tests._collection_order import pytest_configure\n"
# A file of the folder, a file of its parent, then another file of the folder.
SPLIT = ["pkg/sub/test_a.py", "pkg/test_between.py", "pkg/sub/test_b.py"]
NEEDS_FIXTURE = (
    "import os\n\n\ndef test_strict():\n    assert os.environ.get('SUB_STRICT') == '1'\n"
)


def _tree(tmp_path: Path, plugins: str) -> Path:
    files = {
        "pytest.ini": "[pytest]\n",
        "conftest.py": plugins,
        "pkg/__init__.py": "",
        "pkg/test_between.py": "def test_ok():\n    pass\n",
        "pkg/sub/__init__.py": "",
        "pkg/sub/conftest.py": "import pytest\n\n\n@pytest.fixture(autouse=True)\n"
        "def _strict(monkeypatch):\n    monkeypatch.setenv('SUB_STRICT', '1')\n",
        "pkg/sub/test_a.py": NEEDS_FIXTURE,
        "pkg/sub/test_b.py": NEEDS_FIXTURE,
    }
    for rel, body in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(body)
    return tmp_path


def _pytest(tree: Path, *args: str) -> tuple[int, str]:
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    env.pop("PYTEST_ADDOPTS", None)
    run = subprocess.run(  # noqa: S603 - fixed argv, this interpreter
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
        cwd=tree, capture_output=True, text=True, check=False, env=env,
    )  # fmt: skip
    return run.returncode, run.stdout + run.stderr


@pytest.mark.parametrize("workers", [[], ["-n", "2"]], ids=["one-process", "xdist"])
def test_split_arguments_keep_the_folder_fixture(tmp_path: Path, workers: list[str]) -> None:
    rc, out = _pytest(_tree(tmp_path, ORDER + GUARD), *workers, *SPLIT)
    assert rc == 0 and "3 passed" in out, out


@pytest.mark.parametrize("workers", [[], ["-n", "2"]], ids=["one-process", "xdist"])
def test_the_guard_stops_a_run_in_which_a_test_lacks_a_folder_fixture(
    tmp_path: Path, workers: list[str]
) -> None:
    rc, out = _pytest(_tree(tmp_path, LOSE), *workers, "-s", "pkg/sub")
    assert rc != 0, out
    assert LOST in out and "first pkg/sub/test_b.py::test_strict" in out, out
    assert "passed" not in out and "INTERNALERROR" not in out, out
    if not workers:
        assert rc == pytest.ExitCode.USAGE_ERROR, out


# `--pyargs` takes module names, which are not sorted, so these two reach pytest split. A pytest
# that keeps the fixture runs them whole; one that drops it must be stopped.
SPLIT_MODULES = ["--pyargs", "pkg.sub.test_a", "pkg.test_between", "pkg.sub.test_b"]


def test_keyword_selection_cannot_hide_a_lost_fixture(tmp_path: Path) -> None:
    tree = _tree(tmp_path, GUARD)
    (tree / "pkg/sub/conftest.py").write_text(
        "import pytest\n\n\n@pytest.fixture(params=['on', 'off'])\ndef mode(request):\n"
        "    return request.param\n\n\n@pytest.fixture(autouse=True)\n"
        "def _strict(mode, monkeypatch):\n    monkeypatch.setenv('SUB_STRICT', '1')\n"
    )
    rc, out = _pytest(tree, "--collect-only", "-k", "on", *SPLIT_MODULES)
    both = "test_a.py::test_strict[on]" in out and "test_b.py::test_strict[on]" in out
    assert (rc != 0 and LOST in out) or (rc == 0 and both), out


def test_an_expected_failure_cannot_absorb_a_lost_fixture(tmp_path: Path) -> None:
    tree = _tree(tmp_path, GUARD)
    (tree / "pkg/sub/test_b.py").write_text(
        "import os\n\nimport pytest\n\n\n@pytest.mark.xfail(strict=True)\ndef test_strict():\n"
        "    assert os.environ.get('SUB_STRICT') is None\n"
    )
    rc, out = _pytest(tree, *SPLIT_MODULES)
    assert (rc != 0 and LOST in out) or (rc == 0 and "1 xfailed" in out), out


def test_the_guard_accepts_an_order_that_keeps_the_fixture(tmp_path: Path) -> None:
    rc, out = _pytest(_tree(tmp_path, GUARD), "pkg/sub/test_a.py", "pkg/sub/test_b.py")
    assert rc == 0 and "2 passed" in out, out


def test_arguments_are_sorted_by_path_part_and_keep_the_order_within_a_file() -> None:
    args = ["a/b-c/test_x.py", "a/b/test_z.py::t2", "./a/test_m.py", "a/b/test_z.py::t1", "a/b"]
    assert ordered(args, Path("/r")) == [
        "a/b",
        "a/b/test_z.py::t2",
        "a/b/test_z.py::t1",
        "a/b-c/test_x.py",
        "./a/test_m.py",
    ]


def test_this_suite_runs_both() -> None:
    conftest = (ROOT / "tests/conftest.py").read_text()
    assert "check_autouse(config, items)" in conftest
    assert "_collection_order" in conftest
