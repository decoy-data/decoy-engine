Breaking: a chunked table with native and Python columns runs each column on its own backend. Values are unchanged, but a native column keeps its native Arrow type where the all-pandas run widened it, such as `large_string` against `string`.

Breaking: warnings of a mixed chunked table are ordered by column work order, with projection warnings last.

Breaking: `chunked_route` evidence reports `executed_backend` per column for a mixed table, so `pandas_oracle` can appear inside an admitted table, and it carries a new `mixed` key.

### Changed (Mixed native and Python columns on the chunked lane, PER-COLUMN-ROUTING S1, 2026-12-02)

A table with some columns the native kernels cannot run no longer sends every column to pandas. The chunked lane masks the columns that admit natively and runs the rest on the pandas oracle for the same chunk, then builds one output. A created column runs on the oracle together with the columns it reads. Tables in a relationship, and the legacy `run_native_or_oracle_chunked` entry, keep today's single route.

The mixed route lives in `native/chunked/_mixed_route.py` (the plan called it `_mixed_loop.py`), and `frame_columns` moved from `_unified_slice_resident_types.py` into `_chunked_carry.py` beside `carried_columns`, still importable from its old place.
