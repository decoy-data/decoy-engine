### Added (Sample marker in build_run_result, SAMPLE SE4, 2026-11-29)

`build_run_result` takes an optional `sample` keyword that sets `RunResult.sample`, and `decoy_engine.run_result` exports `SampleMarker`. Without the keyword the document has no `sample` key and is unchanged. The `decoy-run-result/v1` contract text now says a sample run sets this member.
