"""Faker pool draw entries shared by the native routes.

The bodies still live in `execution/native/_operator_step.py`; this module is the one
import path the routes and tests use, so the bodies can move here without touching callers.
"""

from __future__ import annotations

from decoy_engine.execution.native._operator_step import (
    sample_faker_array,
    sample_faker_array_positional,
)

__all__ = ["sample_faker_array", "sample_faker_array_positional"]
