### Added (run parameters in the run result, PIPE-PARAMS PP-E1, 2026-12-10)

The run result takes two optional fields, `params` and `params_fingerprint`. Each parameter records its name, the layer that gave it (`cli`, `file` or `default`) and either its redacted location or the kind `secret_ref`; a secret-reference parameter records no scheme, locator or store. `build_run_result(params=...)` sets both fields, and a run with no parameter writes neither, so existing results are unchanged. Exports reduce a recorded location like any other path.

New reason codes: `config/param.undeclared`, `config/param.missing`, `config/param.unused`, `config/param.duplicate`, `config/param.invalid_value`, `config/param.position_unsupported`, `config/param.secret_ref_default`, `config/param.file_unreadable`, `config/param.file_malformed`, `config/param.command_unsupported` and `warning/param.file_undeclared`.
