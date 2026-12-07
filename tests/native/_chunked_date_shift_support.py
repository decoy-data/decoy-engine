"""Shared builders for the C4 (date_shift on the chunked route) tests.

The oracle leg is the same table run through `run_mask_chunked` with a forced-oracle
column beside the date_shift one (`force_oracle`, a numeric-category categorical that is never
native-admitted), so the schema rule applies
to both legs and the comparison is native-chunked vs oracle-chunked, byte for byte.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine import run_mask_chunked
from decoy_engine.config import PipelineConfig
from decoy_engine.execution.native import _chunked_entry
from decoy_engine.vault import VaultWriter
from tests.native._b8_support import (
    FORCE,
    Run,
    assert_same_as_oracle,
    run_one,
    run_pair,
    with_force,
)
from tests.native._chunked_bucket_perturb_support import date_value, spy_index_kernel
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    TABLE,
    force_oracle,
    key_provider,
    make_config,
    passthrough,
    vault_key,
)

# A vault writer goes through the internal entry: the public one refuses it (B-6 B0).
from tests.native._chunked_entry_support import mask_chunked_in_job as _run_mask_chunked
from tests.unit.vault._support import prepared

__all__ = [
    "FORCE",
    "FORMAT_ERROR_REASON",
    "Outcome",
    "Run",
    "assert_same_as_oracle",
    "date_value",
    "ds_col",
    "make_config",
    "passthrough",
    "run_one",
    "run_outcome",
    "run_pair",
    "source",
    "spy_index_kernel",
    "typed_columns",
    "typed_config",
    "typed_pair",
    "with_force",
]

NAMESPACE = "ns_d"
FORMAT_ERROR_REASON = "value is not a parseable date under date_shift"


def ds_col(
    name: str = "d",
    *,
    date_format: str | None = "%Y-%m-%d",
    namespace: str | None = NAMESPACE,
    min_days: int = -30,
    max_days: int = 30,
    group_by: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """A date_shift column. `date_format=None` omits the key (autodetect)."""
    cfg: dict[str, Any] = {"min_days": min_days, "max_days": max_days}
    if date_format is not None:
        cfg["date_format"] = date_format
    if group_by is not None:
        cfg["group_by"] = group_by
    col: dict[str, Any] = {"name": name, "strategy": "date_shift", "provider_config": cfg}
    if namespace is not None:
        col["namespace"] = namespace
    col.update(extra)
    return col


def source(values: Sequence[str | None], *, typ: pa.DataType | None = None) -> pa.Table:
    """A table with the date_shift source `d` and an integer passthrough `p`."""
    return pa.table(
        {
            "d": pa.array(values, typ or pa.string()),
            "p": pa.array(list(range(len(values))), pa.int64()),
        }
    )


@dataclass
class Outcome:
    """One run of `run_mask_chunked` that keeps what a failing run leaves behind."""

    out: list[pa.Table] = field(default_factory=list)
    sink: list[Any] = field(default_factory=list)
    ev: list[Any] = field(default_factory=list)
    error: Exception | None = None
    vault_adds: int = 0
    chunks_pulled: int = 0


class _CountingVault(VaultWriter):
    """A real `VaultWriter` (the entry point type-checks it) that counts `add` calls."""

    def __init__(self, outcome: Outcome) -> None:
        with prepared(vault_key()) as secret:
            super().__init__(secret)
        self._outcome = outcome

    def add(self, entries: Any) -> None:
        self._outcome.vault_adds += 1
        super().add(entries)


def run_outcome(
    config: dict[str, Any],
    chunks: list[pa.Table],
    *,
    base_row_offset: int = 0,
    native_threads: int = 1,
    with_vault: bool = False,
    secret: bytes | None = None,
) -> Outcome:
    """Run to exhaustion or to the first error; never raises. The caller-owned sinks keep
    the failing chunk's record, the route decision and the vault-add count."""
    outcome = Outcome()

    def pulled() -> Any:
        for chunk in chunks:
            outcome.chunks_pulled += 1
            yield chunk

    entry = _run_mask_chunked if with_vault else run_mask_chunked
    try:
        for table in entry(
            config,
            pulled(),
            table=TABLE,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider() if secret is None else key_provider(secret),
            chunk_result_sink=outcome.sink,
            route_evidence_sink=outcome.ev,
            base_row_offset=base_row_offset,
            native_threads=native_threads,
            vault_writer=_CountingVault(outcome) if with_vault else None,
        ):
            outcome.out.append(table)
    except Exception as exc:
        outcome.error = exc
    return outcome


def force_leg(
    columns: list[dict[str, Any]], chunks: list[pa.Table]
) -> tuple[list[dict[str, Any]], list[pa.Table]]:
    return [*columns, force_oracle(FORCE)], [with_force(c) for c in chunks]


def typed_columns(**provider_config: Any) -> list[dict[str, Any]]:
    """A date_shift `d` with no `date_format` and a passthrough `p`."""
    pc = {"min_days": -30, "max_days": 30, **provider_config}
    return [
        {"name": "d", "strategy": "date_shift", "namespace": NAMESPACE, "provider_config": pc},
        passthrough("p"),
    ]


def typed_config(
    directory: Path, first: pa.Table, columns: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """A config over a Parquet source holding `first`, so the plan reads the real Arrow types."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{TABLE}.parquet"
    pq.write_table(first, path)
    cols = columns or typed_columns()
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7, "post_validation": False},
        "sources": {TABLE: {"type": "file", "format": "parquet", "path": str(path)}},
        "targets": {TABLE: {"type": "file", "format": "csv", "path": f"/dev/null.{TABLE}"}},
        "tables": [
            {"name": TABLE, "columns": [{k: v for k, v in c.items() if k != "when"} for c in cols]}
        ],
        "relationships": [],
        "namespaces": {},
    }
    dumped = PipelineConfig.model_validate(raw).model_dump()
    for dumped_col, col in zip(dumped["tables"][0]["columns"], cols, strict=True):
        if "when" in col:
            dumped_col["when"] = col["when"]
    return dumped


def typed_pair(
    directory: Path, chunks: list[pa.Table], columns: list[dict[str, Any]] | None = None
) -> tuple[Run, Run]:
    """(run as configured, forced whole-table oracle run) over the same typed chunks."""
    cols = columns or typed_columns()
    native = run_one(typed_config(directory / "native", chunks[0], cols), chunks)
    forced_chunks = [with_force(c) for c in chunks]
    config = typed_config(directory / "forced", forced_chunks[0], [*cols, force_oracle(FORCE)])
    with mock.patch.object(
        _chunked_entry, "try_mixed", lambda preflight, *_a, **_k: (preflight, None)
    ):
        forced = run_one(config, forced_chunks)
    assert forced.ev[0].native_admitted is False, forced.ev[0]
    return native, forced
