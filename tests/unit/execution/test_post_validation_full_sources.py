"""Post checks on full frame: membership scans read the source from before any quarantine.

A declared output format can drop a row after masking (`declared_casting` post-mask quarantine).
The leakage membership scan must still see that row's source value, so a published cell that
equals it is a leak. Sibling of `test_post_validation_wiring.py`, which holds the
validator-quarantine case of the same rule.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine.declared_casting import LocalProtectedQuarantineSink, ProtectedQuarantineRuntime
from decoy_engine.keyprovider import SecretKeyProvider
from tests.acceptance._f06_support import (
    INT64,
    PROTECTED_QUARANTINE,
    column,
    config,
    run,
    text_table,
    write_csv,
    zero_pad,
)


def _format_drop_hides_leak(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """`code` truncates to 3: row0 "AAAAA" publishes "AAA", which is row1's SOURCE value.

    Row1's `n` (1000) does not fit the 3-wide declared format, so post-mask quarantine drops
    row1. The post-drop source no longer holds "AAA"; the pre-quarantine source still does.
    """
    path = write_csv(tmp_path / "t.csv", ["code", "n"], [["AAAAA", "1"], ["AAA", "1000"]])
    cols = [
        column(
            "code",
            "truncate",
            provider="person_email",
            namespace="ns",
            provider_config={"length": 3},
        ),
        column(
            "n",
            logical_type="integer",
            parse_format=INT64,
            error_policy="quarantine",
            output_format=zero_pad(3),
        ),
    ]
    raw = config(
        cols, source_path=path, table="t", top={"protected_quarantine": PROTECTED_QUARANTINE}
    )
    return raw, {"t": text_table(code=["AAAAA", "AAA"], n=["1", "1000"])}


def test_a_format_drop_does_not_hide_a_substitution_leak(tmp_path: Path) -> None:
    raw, sources = _format_drop_hides_leak(tmp_path)
    sink = LocalProtectedQuarantineSink(
        tmp_path / "q", key_provider=SecretKeyProvider(secret=b"q" * 32)
    )
    runtime = ProtectedQuarantineRuntime(sink=sink, owner="tenant-1", run_id="run-A")
    result = run(raw, sources, post_validation=True, quarantine_runtime=runtime)
    out = result.outputs["t"]
    assert out.num_rows == 1, "the format drop did not happen; the fixture proves nothing"
    assert out.column("code").to_pylist() == ["AAA"]
    assert "leakage" in result.quality_metrics["quality_summary"]["failed_checks"]
    codes = [
        (w["code"], w["column"])
        for w in result.quality_metrics["quality_summary"]["quality_warnings"]
    ]
    assert ("source_value_leak", "code") in codes
