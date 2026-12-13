### Changed (shared own-value identity helpers, NO-OWN-VALUE S0a, 2026-12-13)

The leakage check's cell comparison and cell reader moved to one internal module that later own-value slices share. The leakage check gives the same results as before. No public API changes.
