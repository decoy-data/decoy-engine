"""The harness locale set: the one place the tuple is written. Standard library only.

`check_determinism.py` and `route_cells.py` both import it. It must not import `faker` or
`decoy_engine`: the output-lock worker starts its frozen clock before either loads.
"""

from __future__ import annotations

DEFAULT_LOCALES: tuple[str, ...] = ("en_US", "en_GB", "fr_FR", "de_DE", "es_ES")
