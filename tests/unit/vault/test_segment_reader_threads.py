"""Vault segment reads never start Arrow worker threads (exit-time SIGABRT).

`read_table` defaults to `use_threads=True`; an Arrow worker then holds the Python-backed segment
buffer and releases it on a dying thread at interpreter exit, which aborts the process after the
output is complete. The sentry in `tests/sentry/defects/test_in_memory_parquet_reads.py` keeps in-memory reads
behind one helper; this regression test
opens a vault in fresh interpreters, because the abort only shows at shutdown and only some of
the time.
"""

from __future__ import annotations

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tests.unit.vault._support import KEY, vault_writer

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
