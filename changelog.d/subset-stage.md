### Fixed (interrupted staging removal, SUBSET-STAGE, 2026-12-30)

An interrupt that arrives while a failed run removes its staging folder, in `subset` or any other
output staged as a folder, waits until the removal has ended. It is then raised even if the file
system refused the removal, with the run's own error behind it.
