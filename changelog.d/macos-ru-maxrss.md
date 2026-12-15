### Fixed (macOS peak memory reading, MAC-GATE, 2026-12-14)

On macOS, the peak memory that isolated runs and the memory probe scripts report from `getrusage` is now correct. macOS reports `ru_maxrss` in bytes and Linux in KiB; the old code read both as KiB, so a macOS peak came out 1024 times too high. Linux readings do not change.
