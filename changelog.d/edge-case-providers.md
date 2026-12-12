### Added (edge-case test data providers, EDGE-CASES.1, 2026-12-10)

Six `decoy_native` providers you can name from `strategy: faker`: `edge_case_string`, `edge_case_unicode`, `edge_case_integer`, `edge_case_float`, `edge_case_date` and `edge_case_datetime`. Each emits awkward but type-valid values from a fixed, curated catalogue. Every value is checked against safety rules when the catalogue is built. Pins test the injection text value for value; the pattern check is a backstop.

- One `EdgeCaseAdapter` serves all six. It is poolable and seeds `generate_batch` from the pool seed, so the same seed gives the same pool.
- No config key, strategy or reason code is added, and no default config or template names the providers.
- The default registry grows from 36 to 42 providers. `docs/capability-matrix.md` and `docs/proof-manifest.json` are regenerated, and the draw-site catalogue lists the new generator site.
- A `type: provider` generate column refuses them at compile (`generate_provider_unsupported`); they are masking only.
- A non-deterministic `match_source_cardinality` or `scale_source_cardinality` column on an edge-case provider is refused at compile (`cardinality_target_exceeds_pool`): its pool repeats the catalogue.
