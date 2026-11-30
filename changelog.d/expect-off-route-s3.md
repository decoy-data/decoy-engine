Breaking: a job with a `validators:` block now takes the route the same job takes without it on the auto-chunk streamed, multi-table split, sequential FK, out-of-core FK and generation-with-a-sink routes, so its output bytes are that route's bytes (see `tests/parity/SEMANTIC_DIFFERENCES.md`); the reason codes `route.validators_present` and `runtime.out_of_core_validators_not_admitted` are retired.

### Changed (validators run on the streamed and bounded routes, EXPECT-OFF-ROUTE S3, 2026-11-29)

A `validators:` block no longer keeps a job resident or off the out-of-core route. A write proxy
(`decoy_engine.validators.observe_sink`) wraps the run's sink and hands each published batch to the
run's validation session. The session finishes in `observed_commit`, before the post-scan gate and
before the inner commit, so a failing check raises `ValidatorFailedError` and the ordinary publish
unwind aborts the stage. A validator failure is not recorded as a failed commit. A table that
reaches the sink around the proxy is refused at the commit with `runtime/validator_table_not_observed`.
The proxy keeps the inner sink's capabilities: a write, commit and abort sink gets no `write_batches`,
and a four-method sink keeps all four.

A check that compares output to input (`leak_check`) reads the source rows that match each published
batch: a resident table is sliced at the published offset, a lazy source is read a second time in
batches (scoped columns only), a loader-backed sequential table is kept narrow by the loader tee, and
the out-of-core route feeds the pair at the join. A keyed check (`fk_intact`, `parent_window_respected`,
`reconciliation_holds`) takes parent and child in either order.

Two jobs stay resident: quarantine on the `validation_fail` trigger (`quarantine_enabled`, unchanged),
and a job whose sink is a plain callable that cannot take a written table back
(`route/validators_need_transactional_sink`). The callable receives each table once, after the run is
judged. The out-of-core collector (`_validate_batch.py`) and its admission allowlists are removed, and
the out-of-core route now runs every validator on every strategy. The routing helpers
(`decide_execution_route`, `_sequential_eligible`, `bounded_admission`, `resolve_execution_route`) no
longer take `validators` or `validators_ooc_safe`; the physical plan inputs carry `sink_resident`, the
reason a validator job stays resident for its sink, in place of `validators`. `post_scan_sink_kind`
looks through the validation observer, so the post-scan gate still reads a wrapped reference sink.

The reason codes `route.validators_present` and `runtime.out_of_core_validators_not_admitted` are
tombstoned (`deprecated_in` is stamped at release). `route.validators_need_transactional_sink` is new.
