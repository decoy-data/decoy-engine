### Fixed (files written by a memory measurement, PROBE-PATHS-137, 2026-12-29)

- The memory measurement before a large job writes only into a folder of its own, which is removed
  when it ends. It never writes to the quarantine file or to any other output path of your config, and a
  quarantine file, output directory or staging directory passed to the measurement is not used.
