### Fixed (when-gated categorical admits large_string text, ENGINE-REPIN--GATED-LARGE-STRING, 2026-12-19)

A whole-frame run no longer refuses a `when`-gated `categorical` rule with string labels over a
`large_string` source. The shared admission table now takes both text widths, so the whole-frame and
chunked routes agree. Numeric sources under string labels are still refused with
`gated_string_output_on_numeric_unsupported`.
