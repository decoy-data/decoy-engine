### Fixed (subset staging files, SUBSET-STAGE, 2026-12-30)

The files `subset` stages are readable only by their owner until the output is published; a
published file has the same rights as before. An interrupt that arrives while a failed run removes
its staging folder waits until the folder is gone.
