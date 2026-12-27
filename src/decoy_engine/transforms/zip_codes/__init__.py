"""ZIP code rules in one place for every reader: which cells hold one, and when a cell is enough."""

from __future__ import annotations

from decoy_engine.transforms.zip_codes._cell import read_zip5
from decoy_engine.transforms.zip_codes._own_cell import LARGE_AREA_PEOPLE, reads_own_cell_only

__all__ = ["LARGE_AREA_PEOPLE", "read_zip5", "reads_own_cell_only"]
