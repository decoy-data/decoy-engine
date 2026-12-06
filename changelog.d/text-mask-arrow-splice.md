### Changed (text_mask Arrow splice, TEXT-REDACT-RUST-SPLICE S2a, 2026-12-06)

`text_mask` with `redact` and `passthrough` spans now detects and splices in Rust over Arrow buffers on the unified, chunked, sequential and out-of-core routes. Each span detector and the unmatched-text policy carry their own outcome. A cell the kernel declines is masked whole by the Python oracle, so bytes, notices and the per-cell passthrough warning do not change. Calls to the Rust entry carry at most 65,536 rows.

The run card changes with it. The planned backend for `text_mask` is `rust_companion`. A column reports `rust_companion` as its executed backend only when a batch spliced at least one cell in Rust, and `arrow_python` when it was admitted but idle, or when its config needs the Python splice (`fpe`, `faker` or `date_shift` spans, `replace_with_token`). A failure of the Rust splice after the wheel check follows the same rule as `text_redact`.
