### Fixed (a run can no longer hang on a scratch folder, SCRATCH-LOCK, 2026-12-28)

- A run could stop without a message and never end. Garbage collection can remove a dropped scratch folder at any moment, also while the same thread holds the lock of the folder list, and the removal then waited for that lock. The removal no longer waits.
- The progress channel, `RunResultCollector` and `SpanRecorder` had the same fault when a dropped stream reported its last rows. They no longer wait either. Their numbers and the order of events do not change.
- A progress sink of your own can also be called from garbage collection. If it has a lock, use `threading.RLock` or a queue. `ProgressSink` now says so.
