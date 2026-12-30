"""Import engine modules without the re-exports of their parent packages.

`import decoy_engine.a.b` first runs `decoy_engine/__init__.py`, which loads the whole public API:
configs, plans, every execution route. A pool draw uses none of it, and the harness starts more
than two thousand processes. So a worker puts the packages below in place without running their
`__init__`. Every module that it then imports is the production module, unchanged. A name that only
an `__init__` gives raises an `ImportError`, so a worker fails loud and never draws from less.

Standard library only: it runs before any engine import.
"""

from __future__ import annotations

import importlib.util
import sys

# Packages whose `__init__` gives callers a public API. The root one also adds a `NullHandler`.
REEXPORTING = (
    "decoy_engine",
    "decoy_engine.config",
    "decoy_engine.generation",
    "decoy_engine.generators",
)


def skip_reexports() -> None:
    """Put each package of `REEXPORTING` that is not loaded yet in place without its `__init__`."""
    for name in REEXPORTING:
        if name in sys.modules:
            continue
        spec = importlib.util.find_spec(name)
        if spec is None:
            raise ModuleNotFoundError(name)
        package = importlib.util.module_from_spec(spec)
        sys.modules[name] = package
        parent, _, child = name.rpartition(".")
        if parent:
            setattr(sys.modules[parent], child, package)
