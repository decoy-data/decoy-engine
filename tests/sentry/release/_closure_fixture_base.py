"""Fixture base module for the type-closure walker tests (24zj W0c1).

`Child` inherits these fields, but `_closure_fixture.py` imports neither `np` nor `pa`, so the
walker must resolve each inherited field in the module that declared it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pyarrow as pa


class Stamp:
    """Typed only on `Base`, so `Child` reaches it through an inherited field."""


@dataclass
class Base:
    values: np.ndarray[Any, Any]
    arrow: pa.Array[Any] | None = None
    stamp: Stamp | None = None


class FixtureError(Exception):
    """Reached only through the exception index."""


class ClosedFixtureError(Exception):
    """Reached only through the exception index."""
