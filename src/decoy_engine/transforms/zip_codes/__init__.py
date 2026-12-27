"""Which cells of a column hold a US ZIP code, in one place for every reader."""

from __future__ import annotations

from decoy_engine.transforms.zip_codes._cell import read_zip5

__all__ = ["read_zip5"]
