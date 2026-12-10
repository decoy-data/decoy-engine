### Added (NER model names exported, SCAN-ML-MD M-A, 2026-12-10)

`decoy_engine.detection` exports `DEFAULT_NER_MODEL`, `NER_MODEL_WHEELS`, `NerSurface` and `resolve_ner_model`. A scan or run that names `en_core_web_md` uses the larger model end to end; one that names no model still uses `en_core_web_sm`. A post-scan dismissal only matches a finding made by the model it names. The md cost on organization names is in `docs/records/2026-12-10-ner-md-cost-evidence.json`.
