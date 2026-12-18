### Changed (reference docs for value-keyed masking, KEY-ONE E4, 2026-12-18)

`docs/security/key-derivation.md` now describes the value-keyed model: the mask key controls every masked value drawn by its source value, and the job seed does not key a value-keyed `faker` rule. `docs/execution-backends.md` has a route table for value-keyed `faker` and a Known limits section for the float source on the chunked route and for composite and `nested` columns. `docs/strategies.md` states the default namespace. `CODEMAP.md` and `_MAP.md` list the KEY-ONE modules.
