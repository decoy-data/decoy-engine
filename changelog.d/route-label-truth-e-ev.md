### Fixed (Route evidence records only compiled calls, ROUTE-LABEL-TRUTH E-EV, 2026-12-02)

`text_redact` and `text_mask` columns report `rust_companion` when the compiled span kernel handled at least one batch, and `arrow_python` when it handled none. The chunked merge keeps a compiled chunk whatever order idle chunks arrive in. The out-of-core text dispositions stop counting a call for an empty array. `RouteSummary` gains `compiled_kernel_ran` and `backend_mix`, read from the slice, chunked, out-of-core and sequential evidence (including `group_key` and a mixed REMAP entry).
