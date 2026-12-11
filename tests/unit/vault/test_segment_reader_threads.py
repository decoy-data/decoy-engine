"""Vault segment reads never start Arrow worker threads (exit-time SIGABRT).

`read_table` defaults to `use_threads=True`; an Arrow worker then holds the Python-backed segment
buffer and releases it on a dying thread at interpreter exit, which aborts the process after the
output is complete. The sentry fails any bare Parquet read under `vault/`; the regression test
opens a vault in fresh interpreters, because the abort only shows at shutdown and only some of
the time.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tests.unit.vault._support import KEY, vault_writer

_VAULT_SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine" / "vault"
_READERS = {"read_table", "ParquetFile"}


def _unthreaded_violations(source: str) -> list[int]:
    """Line numbers of `pq.read_table(` / `pq.ParquetFile(` calls without `use_threads=False`."""
    bad: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr not in _READERS:
            continue
        ok = any(
            kw.arg == "use_threads"
            and isinstance(kw.value, ast.Constant)
            and kw.value.value is False
            for kw in node.keywords
        )
        if not ok:
            bad.append(node.lineno)
    return bad


def test_every_vault_parquet_read_is_unthreaded() -> None:
    found = {
        f"{p.name}:{line}": line
        for p in sorted(_VAULT_SRC.rglob("*.py"))
        for line in _unthreaded_violations(p.read_text(encoding="utf-8"))
    }
    assert not found, f"Parquet read without use_threads=False: {sorted(found)}"


def test_sentry_flags_a_bare_read() -> None:
    assert _unthreaded_violations("pq.read_table(x)\n") == [1]
    assert _unthreaded_violations("pq.ParquetFile(x)\n") == [1]
    assert _unthreaded_violations("pq.read_table(x, use_threads=False)\n") == []


_OPEN = (
    "import sys\n"
    "from pathlib import Path\n"
    "from tests.unit.vault._support import KEY, prepared\n"
    "from decoy_engine.vault import open_vault\n"
    "n = len(open_vault(Path(sys.argv[1]), prepared(KEY)).mapping)\n"
    "print(n)\n"
)


@pytest.mark.regression
def test_open_vault_exits_cleanly_in_fresh_interpreters(tmp_path: Path) -> None:
    writer = vault_writer(KEY)
    writer.add([("ns", f"masked-{i}", f"src-{i}") for i in range(50)])
    path = tmp_path / "v.vault"
    writer.write(path)
    repo = Path(__file__).resolve().parents[3]

    def attempt(_: int) -> tuple[int, str]:
        run = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [sys.executable, "-c", _OPEN, str(path)],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        return run.returncode, run.stdout.strip()

    # Parallel so the 30 interpreter start-ups stay inside the default suite's time budget.
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(attempt, range(30)))
    assert results == [(0, "50")] * 30
