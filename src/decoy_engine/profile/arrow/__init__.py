"""Arrow-native profiling: column walks and samples that read Arrow data."""

from __future__ import annotations

from decoy_engine.profile.arrow._arrow_sample import (
    ArrowSampleSource,
    head_table_from_batches,
    sample_table_frame,
)
from decoy_engine.profile.arrow._read_as_text import check_handed_over, refuse_text
from decoy_engine.profile.arrow._walk_arrow import arrow_column_profile

__all__ = [
    "ArrowSampleSource",
    "arrow_column_profile",
    "check_handed_over",
    "head_table_from_batches",
    "refuse_text",
    "sample_table_frame",
]
