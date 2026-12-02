Breaking: a mixed chunked table reports `executed_backend` per column, so `pandas_oracle` can appear inside an admitted table and `chunked_route` carries a new `mixed` key; native columns keep their Arrow type (`large_string` against `string`) and warnings follow column work order with projection warnings last

### Changed (Mixed native and Python columns on the chunked lane, PER-COLUMN-ROUTING S1, 2026-12-02)

A table with some columns the native kernels cannot run no longer sends every column to pandas. The chunked lane masks the columns that admit natively and runs the rest on the pandas oracle for the same chunk, then builds one output. A created column runs on the oracle together with the columns it reads. Tables in a relationship, and the legacy `run_native_or_oracle_chunked` entry, keep today's single route.

The mixed route lives in `native/chunked/_mixed_route.py` (the plan called it `_mixed_loop.py`), and `frame_columns` moved from `_unified_slice_resident_types.py` into `_chunked_carry.py` beside `carried_columns`, still importable from its old place.
