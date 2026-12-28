"""The options each mask strategy reads from its `provider_config`.

Plan compile refuses any other key (`plan/checks/_option_keys.py`) and a value that breaks the
option's description (`plan/checks/_option_values.py`). A strategy that starts to read a
new option gets it here first: `tests/sentry/test_strategy_option_readers.py` fails when engine code
reads a name that is not in its row, or when a name here has no reader. The names that one module
owns (the `date_shift` window, `keep_bin`) come from that module.
"""

from __future__ import annotations

from collections.abc import Mapping

from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.option_row import OptionRow, option_row, option_table
from decoy_engine.transforms.option_lists._computed_rows import COMPUTED_ROWS
from decoy_engine.transforms.option_lists._identity_rows import IDENTITY_ROWS

__all__ = ["STRATEGY_OPTION_KEYS"]

# The options of each mask strategy.
STRATEGY_OPTION_KEYS: Mapping[str, OptionRow] = option_table(
    option_row(SafeText.const("passthrough")),
    option_row(SafeText.const("shuffle")),
    option_row(SafeText.const("tokenize")),
    # A foreign key child takes its values from the parent key.
    option_row(SafeText.const("from_parent")),
    *IDENTITY_ROWS,
    *COMPUTED_ROWS,
)
