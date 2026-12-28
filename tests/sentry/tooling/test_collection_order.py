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
GUARD = "from tests._autouse_guard import pytest_runtest_setup\n"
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
def test_the_guard_fails_a_test_that_lost_a_folder_fixture(
    tmp_path: Path, workers: list[str]
) -> None:
    # Without the sort the arguments reach pytest as given. If a later pytest keeps the fixture,
    # this run passes and the sort can go.
    rc, out = _pytest(_tree(tmp_path, GUARD), *workers, *SPLIT)
    assert rc == 1, out
    assert "autouse fixtures not applied" in out and "_strict of pkg/sub/conftest.py" in out, out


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
    assert "from tests._autouse_guard import pytest_runtest_setup" in conftest
    assert "_collection_order" in conftest
