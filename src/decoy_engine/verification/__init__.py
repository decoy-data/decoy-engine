"""decoy_engine.verification - post-mask verification pass.

Public entry point:
    run_post_mask(...) -> PostMaskReport

Runs AFTER a successful mask job (residual-PII re-scan, FK preservation, policy
validation). Post-scan phase: the entrypoint is `run_post_mask`, returning a
`PostMaskReport` under the `"post-scan-integrity/v3"` schema, gated by the
`post_scan.integrity` config field. Depends on `decoy_engine.detection` only.

`check_unmasked_columns` is the other half, before a run: which sensitive source columns the
pipeline leaves unmasked (`verification.prerun`).
"""

from decoy_engine.plan.checks.derive_targets import derived_target_notices
from decoy_engine.verification.passthrough import passthrough_columns
from decoy_engine.verification.postmask import (
    SCHEMA_VERSION,
    FKPreservationFinding,
    PolicyValidationFinding,
    PostMaskReport,
    ResidualPIIFinding,
    Severity,
    run_post_mask,
)
from decoy_engine.verification.prerun import check_unmasked_columns

__all__ = [
    "SCHEMA_VERSION",
    "FKPreservationFinding",
    "PolicyValidationFinding",
    "PostMaskReport",
    "ResidualPIIFinding",
    "Severity",
    "check_unmasked_columns",
    "derived_target_notices",
    "passthrough_columns",
    "run_post_mask",
]
