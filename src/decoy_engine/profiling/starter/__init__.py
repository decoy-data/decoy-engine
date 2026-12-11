"""decoy_engine.profiling.starter - rule modules of the starter config.

`profiling/` holds its direct-module cap, so new rules that decide a starter column live here.
`_starter_config` calls them and builds the suggestion; nothing outside `profiling` reaches into
a rule module.
"""

from decoy_engine.profiling.starter._check import check_starter_config, swap_placeholder_namespaces
from decoy_engine.profiling.starter._keys import KeyRules, SharedKey, join_claim, key_rules

__all__ = [
    "KeyRules",
    "SharedKey",
    "check_starter_config",
    "join_claim",
    "key_rules",
    "swap_placeholder_namespaces",
]
