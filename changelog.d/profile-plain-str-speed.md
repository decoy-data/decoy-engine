### Fixed (Profiling speed on plain text columns, 2026-12-02)

Profiling an object column whose cells are all plain `str` reads each cell directly again, instead of one text conversion call per cell. On 1M rows x 8 columns this takes profiling from about 22 s back to about 20 s of CPU on the Linux test node. Values, index and dtype are unchanged. The profile speed test now measures process CPU time, with a 50 s bound.
