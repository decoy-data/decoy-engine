### Changed (run-time inference sentry counts only real guess sites, INFER-NARROW, 2026-12-23)

`tests/sentry/layout/test_no_runtime_inference.py` no longer counts callers of a function that holds a guess site. Typing the helper clears every caller, so callers are not a debt of their own. A call into a setup-time file is still counted. The 860 `via:` rows and their approved-growth rows are gone. No behavior change.
