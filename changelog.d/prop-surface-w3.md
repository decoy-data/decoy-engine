Breaking: `CallbackSink`, `StructuredEventsSink`, `emit_lineage`, `emit_step`, `emit_throughput_sample` and `event_to_dict` are no longer importable from `decoy_engine`; import the sinks and `event_to_dict` from `decoy_engine.progress`, and the three `emit_*` helpers from `decoy_engine.context`

### Removed (progress and context helper root re-exports, PROP-SURFACE-W3, 2026-12-05)

The six names above leave the `decoy_engine` root. They stay in `decoy_engine.progress` and `decoy_engine.context` with the
same objects and behavior. The CLI source does not import them from the root; one CLI test imports `event_to_dict` and moves
with the repin.
