### Fixed (a run can no longer hang on a scratch folder, SCRATCH-LOCK, 2026-12-28)

- A run could stop without a message and never end. Garbage collection can remove a dropped scratch folder at any moment, also while a thread holds the lock of the folder list, and the removal then waited for that lock. The list needs no lock now.
- The progress channel, `RunResultCollector` and `SpanRecorder` had the same fault when a dropped stream reported its last rows. It is fixed there too. Their numbers do not change.
- `SpanRecorder` takes a time that is too large for nanoseconds as zero. It raised an `OverflowError`, and the progress channel counted a failed sink.
- `ProgressSink` now says what it promises: each event has its own number, and events arrive in that order when no two are emitted at the same time. Events of two threads can overlap and arrive out of order, as before. So can an event that garbage collection emits while its thread emits another.
- A progress sink of your own can also be called from garbage collection. If it needs a lock, use `queue.SimpleQueue` or `threading.RLock`, not `threading.Lock` or `queue.Queue`.
