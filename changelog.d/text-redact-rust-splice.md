### Changed (text_redact Rust splice, TEXT-REDACT-RUST-SPLICE S1c, 2026-12-05)

`text_redact` now detects and splices spans in Rust over Arrow buffers on the unified, chunked, sequential and out-of-core routes. A cell the kernel declines is repaired through the Python oracle. Masked bytes, null positions and schema do not change.

The run card changes with it. The planned backend for `text_redact` is `rust_companion`. A column reports `rust_companion` as its executed backend only when a batch spliced at least one cell in Rust, and `arrow_python` when it was admitted but idle (all null, all declined, or a `when:` predicate that selected no row). The `when:` branch counts as activated when the predicate selected a row, even if every cell ran on Python. A failure of the Rust splice after the wheel check raises the fixed `text_splice_output_invalid` error and is not retried on Python.
