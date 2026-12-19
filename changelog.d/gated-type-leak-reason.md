### Added (assembler refusal for an unstorable masked column, GATED-TYPE-LEAK, 2026-12-17)

New pending reason `runtime/masked_output_not_convertible`. The output assembler raises it when a masked column holds values that no single Arrow type can store together, in place of a raw `ArrowInvalid` that quoted a source value. The message names at most the column.
