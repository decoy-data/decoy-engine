Status: record

# PROP-FALLBACK E-F2: A5 census evidence

Base: engine `origin/main` at 79b8c9b17. Plan: `docs/plans/2026-11-25-prop-fallback.md`, section 3.

## Method

A temporary recorder (not committed) ran inside the `except Exception` of `execution/_unified_slice.py`. It wrote `type(exc).__qualname__`, the last frame of the traceback and the reason code for every exception that reached the handler. It also wrote one line per activated slice, so each run shows its activation count. Run on the Apple test machine (macOS arm64) and the Linux test machine (Linux). The test file `test_unified_slice_exception_boundary.py` injects faults on purpose, so its reroutes are excluded below.

## Census

| Suite | Node | Result | Activations | Reroutes outside the boundary test |
|---|---|---|---|---|
| `tests/physical` | Mac | 1592 passed, 784 skipped (companion absent), 26 failed (17 are the new red tests, the rest listed in "Failures") | 248 | 3 (table below) |
| `tests/parity`, `tests/native`, `tests/integration` (golden and `compat_corpus`) | Mac | 11559 passed, 3662 skipped, 38 xfailed | 191 | 0 |
| `tests/unit/execution` | the Linux test machine | 10766 passed, 1 failed, 1275 skipped | 877 | 4 (all injected `RuntimeError`, below) |
| `pytest testflight -m testflight` | Mac | 148 passed | 0 | void: zero activations |

Reroutes found:

| Class | Raise site | Reason code | Test | Verdict |
|---|---|---|---|---|
| `StrategyError` | `execution/native/_kernels_scalar.py:370` | `fpe_unencryptable_domain` | `test_c6b_i_text_mask_unified.py::test_fail_closed_parity_flag_on_and_off` | user error. The lane builds it with `text_mask_fail_closed_error`, the oracle's constructor. Not a lane bug, not reroutable: it propagates. |
| `StrategyError` | `execution/_when_gate.py:435` | `when_expression_error` | `test_c8_ii_unified_when.py::test_6_a_predicate_that_raises_declines_before_any_node_runs` and `::test_a_declined_predicate_failure_lo...` | user error, same constructor as the oracle (the gate is shared). Propagates. |
| `RuntimeError` (mock) | `unittest/mock.py` | none | `test_r3_failure_publication_trace.py` (2 tests), `test_r3_route_executors.py::ff_unified_fallback`, `test_r3_within_route_baseline.py::ff_unified_fallback` | fault injection only. The scenario fixtures in `_r3_scenarios.py` now inject `pyarrow.ArrowInvalid`, which stays reroutable. |

No `ArrowInvalid`, `ArrowTypeError`, `MemoryError`, `ValueError`, `KeyError` or `TypeError` came from real data in any suite. No lane bug was found, so no production file beyond the two E-F2 files changed.

## Failures during the census

- `tests/unit/execution/test_auto_chunk_output_delta.py::test_pytest_current_test_is_not_read_by_the_engine`: caused by the recorder reading `PYTEST_CURRENT_TEST`. Not in the committed code.
- The 9 non-new `tests/physical` failures on the Mac are `test_bench_compare_harness.py` (6) and `test_bench_gen_pool_harness.py` (3). The harness refuses `sys.platform='darwin'` ("RSS evidence (os.wait4 ru_maxrss) is Linux-only"). They are macOS-only and unrelated to the lane.

## AT-A5b parity table (lane type and code beside oracle)

| Cell | Lane (`unified_slice_enabled=True`) | Oracle (`False`) | Test |
|---|---|---|---|
| FPE sub-floor, no `sub_floor_span` | `StrategyError`, `fpe_unencryptable_domain`, strategy `text_mask` | same | `test_lane_error_matches_oracle_error[fpe_sub_floor_no_policy]` |
| `when:` expression error | `StrategyError`, `when_expression_error` | same | `[when_expression_error]` |
| FPE checksum failure | needs the compiled companion; skipped on both nodes | not run | `[fpe_checksum_failure]` (skips without the companion) |
| E-F0 `_mask_span` `ConfigError` | needs the companion | not run | not built |
| provider failure | `PoolBuildFailed` handler unchanged; propagates the original | same | `test_r3_failure_publication_trace.py::test_unified_lane_distinguishes_miss_invariant_and_provider_failure` |
| validator or quarantine | validators are admitted (the error comes from the caller's `_render_and_seal`, outside the `try`); quarantine is declined at admission | same | `test_admission_declines_quarantine_so_finalize_write_branch_is_unreachable` |

## OQ-3 flight

`scripts/test_flight.py` ran under a wrapper that counted `unified_slice_unexpected_exception_reroute` log records. Result: `native_companion_status().ok` is False on both nodes (the `decoy-engine-native` companion is not installed), the flight shows 0 activations and 0 reroute records. Per the plan this is a void flight, not a clean one. The OQ-3 gate is not met by this run. The prodsim set was not run (the prodsim branch is paused).
