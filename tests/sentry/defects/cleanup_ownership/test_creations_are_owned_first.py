"""A path the isolated driver creates is recorded by the run's ledger before it is made.

The scanner reads the real tree (it must be clean) and seeded copies (each rule must bite).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.sentry.defects import _defect_scan as scan
from tests.sentry.defects.cleanup_ownership import _ownership_scan as own


def test_the_engine_tree_is_clean() -> None:
    found = own.scan_tree(scan.SRC)
    assert not found, "a creation or removal bypasses the cleanup owner:\n" + "\n".join(found)


def _tree(tmp_path: Path, replace: dict[str, str]) -> Path:
    """A copy of the scanned files, with the named ones replaced by a seed."""
    root = tmp_path / "decoy_engine"
    for rel in (*own.DRIVER, *own.EVIDENCE, own.PROTECTED_DIR):
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(replace.get(rel, (scan.SRC / rel).read_text(encoding="utf-8")))
    return root


DRIVER_SEEDS = {
    "exitstack": "from contextlib import ExitStack\nstack = ExitStack()\n",
    "aliased_exitstack": "import contextlib as c\nstack = c.ExitStack()\n",
    "receiver_callback": "def f(rollback, p):\n    rollback.callback(print, p)\n",
    "pop_all": "def f(rollback):\n    rollback.pop_all()\n",
    "finalize": "import weakref\ndef f(x):\n    weakref.finalize(x, print)\n",
    "bare_finalize": "from weakref import finalize\ndef f(x):\n    finalize(x, print)\n",
    "rmtree": "import shutil\ndef f(p):\n    shutil.rmtree(p)\n",
    "remove_tree": "def f(p):\n    _fdtree.remove_tree(p)\n",
    "unlink": "def f(p):\n    p.unlink()\n",
    "pq_writer": "import pyarrow.parquet as pq\ndef f(t, p):\n    pq.write_table(t, p)\n",
    "ipc_writer": "import pyarrow as pa\ndef f(s, p):\n    pa.ipc.new_stream(p, s)\n",
}


@pytest.mark.parametrize("seed", sorted(DRIVER_SEEDS))
@pytest.mark.parametrize("module", own.DRIVER)
def test_driver_rules_bite(tmp_path: Path, module: str, seed: str) -> None:
    real = (scan.SRC / module).read_text(encoding="utf-8")
    root = _tree(tmp_path, {module: real + "\n" + DRIVER_SEEDS[seed]})
    found = own.scan_tree(root)
    assert any(module in f for f in found), seed


def test_ledger_removal_and_adapter_writers_pass(tmp_path: Path) -> None:
    ok = (
        "def f(ledger, p, stage, table):\n"
        "    ledger.remove_attempt(p)\n"
        "    arrow_adapter.write_table(table, stage, 'c.parquet')\n"
    )
    module = own.DRIVER[0]
    real = (scan.SRC / module).read_text(encoding="utf-8")
    assert own.scan_tree(_tree(tmp_path, {module: real + "\n" + ok})) == []


EVIDENCE_SEEDS = {
    "is_dir": "def f(p):\n    return p.is_dir()\n",
    "exists": "def f(p):\n    return Path(p).exists()\n",
    "os_stat": "import os\ndef f(p):\n    return os.stat(p)\n",
    "lstat": "def f(p):\n    return p.lstat()\n",
    "forwarded": "def f(stage):\n    return stage.is_file()\n",
}


@pytest.mark.parametrize("seed", sorted(EVIDENCE_SEEDS))
@pytest.mark.parametrize("module", own.EVIDENCE)
def test_evidence_modules_look_at_no_path(tmp_path: Path, module: str, seed: str) -> None:
    real = (scan.SRC / module).read_text(encoding="utf-8")
    root = _tree(tmp_path, {module: real + "\n" + EVIDENCE_SEEDS[seed]})
    assert any(module in f for f in own.scan_tree(root)), seed


CREATE_SEEDS = {
    "before_acquire": "def g(ledger, p):\n    _create_level(p)\n    ledger.acquire(p, lambda o: None)\n",
    "closed_over": "def g(ledger, p):\n    made = _create_level(p)\n    ledger.acquire(p, lambda o: made)\n",
    "in_arguments": "def g(ledger, p):\n    ledger.acquire(_create_level(p), lambda o: None)\n",
}
CREATE_PASSES = {
    "bare_name": "def g(ledger, p):\n    ledger.acquire(p, _create_level)\n",
    "lambda": "def g(ledger, p):\n    ledger.acquire(p, lambda operand: _create_level(operand))\n",
    "keyword_lambda": "def g(ledger, p):\n    ledger.acquire(p, create=lambda operand: _create_level(operand))\n",
    "partial": "import functools\ndef g(ledger, p):\n    ledger.acquire(p, functools.partial(_create_level))\n",
}


@pytest.mark.parametrize("seed", sorted(CREATE_SEEDS))
def test_create_level_outside_acquire_fails(tmp_path: Path, seed: str) -> None:
    real = (scan.SRC / own.PROTECTED_DIR).read_text(encoding="utf-8")
    root = _tree(tmp_path, {own.PROTECTED_DIR: real + "\n" + CREATE_SEEDS[seed]})
    assert any("_create_level" in f for f in own.scan_tree(root)), seed


@pytest.mark.parametrize("seed", sorted(CREATE_PASSES))
def test_create_level_as_acquires_callback_passes(tmp_path: Path, seed: str) -> None:
    real = (scan.SRC / own.PROTECTED_DIR).read_text(encoding="utf-8")
    root = _tree(tmp_path, {own.PROTECTED_DIR: real + "\n" + CREATE_PASSES[seed]})
    assert own.scan_tree(root) == []


def test_the_public_fileaccess_api_exports_no_removal_function() -> None:
    from decoy_engine import fileaccess

    assert not {"remove_tree", "remove_confirmed", "rmtree"} & set(fileaccess.__all__)
