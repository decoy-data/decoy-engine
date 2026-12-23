"""AT-T8: the built wheel ships the GeoNames parquet and its credit, and no locality CSV.

Marked `packaging`; run by the packaging-gate job. It builds the wheel the way the PyPI path does.
"""

from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.packaging

pytest.importorskip("build", reason="wheel-build frontend not installed (packaging-gate only)")

_REPO_ROOT = Path(__file__).parents[2]
_PARQUET = "decoy_engine/reference_tables/data/us_zip5_city_state.parquet"


def test_wheel_ships_the_geonames_table_credit_and_no_locality_csv(tmp_path: Path) -> None:
    result = subprocess.run(  # noqa: S603 -- static argv, no untrusted input
        [sys.executable, "-m", "build", "--outdir", str(tmp_path)],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    (wheel,) = tmp_path.glob("*.whl")
    with zipfile.ZipFile(wheel) as zf:
        names = zf.namelist()
        assert _PARQUET in names
        assert zf.getinfo(_PARQUET).file_size < 1_000_000
        assert not [n for n in names if n.lower().endswith(".csv")]
        notice = next(n for n in names if n.endswith("licenses/NOTICE") or n.endswith("/NOTICE"))
        assert "GeoNames" in zf.read(notice).decode("utf-8")
