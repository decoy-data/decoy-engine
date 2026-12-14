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
import pytest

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


def _drop_hides_leak(tmp_path: Path, second_n: str) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """`code` truncates to 3: row0 "AAAAA" publishes "AAA", which is row1's SOURCE value.

    Row1's `n` is dropped by quarantine: "1000" does not fit the 3-wide declared format (a
    format drop after masking), "bad" does not parse as an integer (a parse drop before
    masking). Either way the post-drop source no longer holds "AAA"; the pre-quarantine
    source still does.
    """
    path = write_csv(tmp_path / "t.csv", ["code", "n"], [["AAAAA", "1"], ["AAA", second_n]])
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
    return raw, {"t": text_table(code=["AAAAA", "AAA"], n=["1", second_n])}


def _run_with_quarantine(
    tmp_path: Path, raw: dict[str, Any], sources: dict[str, pa.Table]
) -> dict[str, Any]:
    sink = LocalProtectedQuarantineSink(
        tmp_path / "q", key_provider=SecretKeyProvider(secret=b"q" * 32)
    )
    runtime = ProtectedQuarantineRuntime(sink=sink, owner="tenant-1", run_id="run-A")
    return run(raw, sources, post_validation=True, quarantine_runtime=runtime)


def _warnings(result: Any) -> list[dict[str, Any]]:
    return result.quality_metrics["quality_summary"]["quality_warnings"]


@pytest.mark.parametrize("second_n", ["1000", "bad"], ids=["format_drop", "parse_drop"])
def test_a_quarantine_drop_does_not_hide_a_substitution_leak(tmp_path: Path, second_n: str) -> None:
    raw, sources = _drop_hides_leak(tmp_path, second_n)
    result = _run_with_quarantine(tmp_path, raw, sources)
    out = result.outputs["t"]
    assert out.num_rows == 1, "the drop did not happen; the fixture proves nothing"
    assert out.column("code").to_pylist() == ["AAA"]
    assert "leakage" in result.quality_metrics["quality_summary"]["failed_checks"]
    assert ("source_value_leak", "code") in [(w["code"], w["column"]) for w in _warnings(result)]


def test_a_format_drop_keeps_the_shuffle_fixed_point_warning(tmp_path: Path) -> None:
    """Positional checks read the row-aligned source, so a dropped row cannot skip them."""
    path = write_csv(tmp_path / "t.csv", ["s", "n"], [["X", "1"], ["X", "1000"]])
    cols = [
        column("s", "shuffle", namespace="s_ns", deterministic=True),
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
    result = _run_with_quarantine(tmp_path, raw, {"t": text_table(s=["X", "X"], n=["1", "1000"])})
    assert result.outputs["t"].num_rows == 1, "the format drop did not happen"
    fixed = [w for w in _warnings(result) if w["code"] == "value_reuse_fixed_point"]
    assert [w["detail"]["fixed_point_count"] for w in fixed] == [1]
