"""Shared stand-ins for the nested strategy handler tests."""

from __future__ import annotations

from decoy_engine.plan._types import ColumnSeed
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

_JOB_SEED = b"\xca\xfe" * 4  # 8 bytes


def _seed(provider_config: dict, namespace: str | None = None) -> ColumnSeed:
    return ColumnSeed(
        namespace=namespace,
        strategy="nested",
        provider=None,
        backend_type="decoy_native",
        backend_version="1",
        cardinality_mode="reuse",
        deterministic=False,
        provider_config=tuple(sorted(provider_config.items())),
    )


class _FakeCtx:
    def __init__(self) -> None:
        # Real StrategyContext carries a `row_errors` list; the malformed-cell
        # fail-closed path appends to it, so the stand-in needs one too.
        self.row_errors: list = []
        # A seeded categorical child reads the mask key and the row offset.
        self.job_seed = _JOB_SEED
        self.mask_key = THROWAWAY_KEY_PROVIDER.mask_key()
        self.mask_root = self.mask_key
        self.row_offset = 0
        # formula reads the gate positions to name a failing row; a flat run has no when: gate.
        self.gate_positions = None
        # date_shift reads where a column sits in the plan; a flat run has no plan entries.
        self.nested_outer_column = ""
        self.current_table = ""
        self.native_date_columns: dict = {}
        self.declared_date_columns: frozenset = frozenset()
