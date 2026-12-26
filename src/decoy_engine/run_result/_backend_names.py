"""The one backend vocabulary: the words a lane records for what ran, and the words that sum them up.

The operator registry and the lanes write these words, ``route_summary`` reads them and the run
record refuses any other. This leaf sits in ``run_result``, as ``_route_names`` does, because that
package is below ``execution`` in the layer contract. ``execution/_operator_registry.py`` exports
the constants again for the lanes. Each constant is typed by its closed set, so a word the set
lacks fails the type check.
"""

from __future__ import annotations

from typing import Final, Literal

__all__ = [
    "ARROW_PYTHON",
    "NOT_OBSERVED",
    "PANDAS_ORACLE",
    "PYTHON_PANDAS",
    "PYTHON_SCALAR",
    "RUST_COMPANION",
    "RUST_POOL_SELECT",
    "BackendMix",
    "BackendName",
]

BackendName = Literal[
    "rust_companion",
    "rust_pool_select",
    "arrow_python",
    "pandas_oracle",
    "python_scalar",
    "python_pandas",
]
# What a run's columns ran on, taken together.
BackendMix = Literal["compiled", "arrow", "mixed", "python", "not_observed"]

RUST_COMPANION: Final[BackendName] = "rust_companion"
RUST_POOL_SELECT: Final[BackendName] = "rust_pool_select"
ARROW_PYTHON: Final[BackendName] = "arrow_python"
PANDAS_ORACLE: Final[BackendName] = "pandas_oracle"
# The out-of-core route's per-value Python kernels (`kernel/_scalar`): neither the pandas oracle nor
# an Arrow-Python kernel, so its hash loop must not borrow either label in caller-visible evidence.
PYTHON_SCALAR: Final[BackendName] = "python_scalar"
# The out-of-core route's declined bucket_perturb path: `apply_bucket_perturb` over a pandas Series.
# Not the whole-frame pandas oracle route, and not a per-value scalar loop either.
PYTHON_PANDAS: Final[BackendName] = "python_pandas"
# A masked column no lane observed running (sequential and streamed out-of-core publish no
# dispatch evidence): the summary says so rather than imply a backend.
NOT_OBSERVED: Final[BackendMix] = "not_observed"
