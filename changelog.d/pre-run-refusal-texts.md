### Fixed (pre-run refusals say what to change, F09, 2026-12-30)

The texts for a CSV source without `has_header`, for a listed column that the source does not
have and for a `post_scan` setting that has no effect now say what to change. The refusal for a
missing column carries its place as the error's `path`.
The path gives, by list positions, where the config declares the column: its `columns` entry, a `drop_column`
transform or a relationship child.
