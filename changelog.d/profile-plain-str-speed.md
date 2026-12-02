### Fixed (Profiling speed on plain text columns, PERF-PROFILE-CPU, 2026-12-02)

Profiling an object column whose cells are all plain `str` reads each cell with the builtin `str` again, instead of one `cell_text` call per cell. Values, index and dtype are unchanged; a `str` subclass, bytes or any other cell keeps the `cell_text` path. The profile speed test now measures process CPU time, with a 50 s bound.
