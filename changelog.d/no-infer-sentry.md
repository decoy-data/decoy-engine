### Added (pandas-import and run-time inference sentries, NO-INFER-SENTRY, 2026-12-22)

Two test guards freeze today's pandas use and run-time type inference so neither can grow. `tests/sentry/layout/test_no_pandas_import.py` counts pandas imports and `to_pandas` or `from_pandas` conversions in `src/`. `tests/sentry/layout/test_no_runtime_inference.py` counts calls that guess a type from cell values in the run-time packages. Each reads one baseline under `tests/sentry/baselines/`, which may only shrink. No behavior change.
