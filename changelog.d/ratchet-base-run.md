### Changed (ratchet base run, RG-E3, 2026-11-29)

Test tooling only; no engine behavior changes. `scripts/dev/ratchet_check.py --with-base` runs the checker copied from the merge base against the branch tree, so a branch cannot excuse a baseline change by editing the checker or its helpers. The gate's `sentry` step uses it on the branch tree, fails when the checker is missing, and prints decision and waiver lines to stderr even when it passes. A new registry field is admitted only with a fresh `[checker_change]` row, a matching checker edit, and no baseline edit.
