### Added (declared output types of masked columns, OUTPUT-SCHEMA S1a, 2026-12-24)

`decoy_engine.plan._output_type` states the Arrow type a masked column is published with from the
validated config and the source schemas, or that it declares none. It is internal by path, nothing
calls it and no behavior changes.
