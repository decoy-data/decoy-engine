"""The two class sets the F31 AE1c2 sentry and the control test share.

`CONTROLLED_CLASSES` names shaped engine errors (own constructor) that may take a wrapped message,
each with a run-time control in `tests/unit/safe_output/test_converted_error_controls.py`. It is
empty: no shaped class is wrapped in 1.0. `NEVER_WRAP_CLASSES` names the classes whose literal is
a closed token the constructor looks up, so a wrapper would break the lookup at raise time.
"""

from __future__ import annotations

CONTROLLED_CLASSES: frozenset[str] = frozenset()

NEVER_WRAP_CLASSES: frozenset[str] = frozenset(
    {
        "SpecRefusedError",
        "StrictJsonError",
        "ScanSetReadError",
        "BaselineBindingError",
        "_ProbeStepError",
        "ScanSourceError",
    }
)
