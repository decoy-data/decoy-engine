"""The job seed a config gets when it sets none.

`global_settings.seed` is optional. A config with no seed, or a seed of `None`, runs as seed 0.
The plan's seed validator and `profile_source` both read this constant, so they agree.
`contracts` sits below `plan` and `profile` in the layer order, so both may import it.
"""

from __future__ import annotations

from typing import Final

DEFAULT_SEED: Final = 0
