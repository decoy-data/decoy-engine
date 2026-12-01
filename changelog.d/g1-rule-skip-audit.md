### Changed (gate verdict, TEST-SPEED--G1-rule, 2026-12-01)

`scripts/dev/gates.sh` now fails when a test skips and no CI lane runs it. A skip is accepted when its file is under a path a companion-present job runs, or its reason is listed in `ci/companion-runs.toml` with the job that runs it. The gate prints the rest under `UNRUN SKIPS` and exits 1 in every mode. A test sentry keeps the registry equal to `native-companion.yml`. The companion-present job now also runs four companion-gated files that no lane ran, and names the output metadata canary by node id.
