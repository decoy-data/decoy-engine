### Fixed (CSV source with a header refuses a NUL byte and a lone CR, QA-CONNECT-1, 2026-12-24)

A CSV source with `has_header: true` now refuses a NUL byte (`source_file.nul_byte`) and a lone carriage return (`source_file.lone_cr`), as a headerless source already did. Before, a lone CR split a record and changed the row count. The check is one guarded byte stream that the parser reads, so it covers exactly the bytes the parser consumes, including a NUL in the header of a zero-row read.
