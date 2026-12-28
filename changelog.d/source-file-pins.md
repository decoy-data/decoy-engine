### Changed (a source file changed during a run is refused, SOURCE-FILE-PINS, 2026-12-28)

- A CSV or fixed-width source file replaced, rewritten or removed between the first read of a run
  and the end of its last data read is refused with `runtime.lazy_source_changed`, and nothing is
  published. An unchanged file gives the same output as before.
- `profile_source` refuses a supplied lazy source whose file changed, before or while it profiles
  the described file.
- The mixed route refuses a lazy source that changed after the route was planned; it no longer
  continues on the full-frame route with the new file.
- The worker process of `run_pipeline_isolated` reads the source paths again.
