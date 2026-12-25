Breaking: `run_config_only_checks`, `compile_plan`, `run_pipeline`, `run_mask_chunked`, `run_mask_pipeline_chunked` and `estimate_job_capacity` refuse a config whose `tables`, `columns`, `generate_columns`, `transforms`, `relationships`, `children` or key `columns` is not a list

### Changed (config containers are lists of mappings, OPTION-VALUE-RULES-C, 2026-12-25)

A config passed as a mapping holds lists (`list` or a subclass) for `tables`, a table's `columns`, `generate_columns` and `transforms`, `relationships`, a relationship's `children` and each key `columns`; table, column and relationship entries are mappings (`dict` or a subclass). A tuple, a set, an iterator, a string or a mapping in a list position is refused before the config is read. `estimate_job` does not raise: for such a config it returns an estimate with route `unknown` that is not priceable. A config loaded from YAML or JSON, or dumped from `PipelineConfig`, already has this form.

Reason: new `plan/config_container_invalid`.
