### Added (routing flag constants, PROP-SURFACE E-S1d-a1, 2026-11-30)

`_pipeline_routing.USE_BYTE_ESTIMATE_ROUTING` and `USE_PROBE_ROUTING` are the single place that turns the byte-estimate and probe routing off. Both stay on, and `run_pipeline` is unchanged. A test overrides them with the `routing_overrides` fixture ahead of the keyword removal.
