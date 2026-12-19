### Fixed (when-gated categorical admits large_string text, ENGINE-REPIN--GATED-LARGE-STRING, 2026-12-19)

A whole-frame run no longer refuses a `when`-gated `categorical` rule with string labels over a
`large_string` source. The shared admission table now takes both text widths, so the whole-frame and
chunked routes agree. Numeric sources under string labels are still refused with
`gated_string_output_on_numeric_unsupported`.

The column type of a `when`-gated text categorical no longer depends on how many rows the gate
matches, the pandas storage of the column or the chunk boundaries: it is always the label type
(`string`), on the whole-frame and the chunked route. A column that holds more than 2 GiB of text
is written as several `string` arrays. A single text value that is larger than 2 GiB and survives
the gate is refused with `chunked_schema_mismatch`; replacing it with a short label is not.
