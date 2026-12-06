### Fixed (Strict discovery no longer forwards a marked library error, F25 S2a-0, 2026-12-05)

Under a strict file policy, a DuckDB error in `run_discovery_sql` that the engine recognises as a
memory failure by its text is now raised again as the same type around fixed text. Before, the
library message went out unchanged and could quote a source cell. A memory error nested in the
chain is raised as a fresh typed error with the fixed text. The local policy is unchanged.
