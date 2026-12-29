### Changed (starter configs read whole-number keys as text, READ-AS-TEXT, 2026-12-29)

- `starter_config` adds each integer column of a Parquet file that it hashes to `read_as_text` of the source. The same ID then gets the same masked value in a Parquet file and in a CSV file. In two separate runs this needs the same namespace, the same `hash` settings, the same mask secret and the same spelling of the ID. A starter uses the column name as the namespace, so give name variants such as `cust_id` and `custId` one namespace.
- A key that is text in one file and an integer in a Parquet file is now one shared key, with one namespace.
- The keys of a declared relationship are decided together. If one of them must stay a number, such as a decimal, none gets the line, and the note says why.
- A review decides again from its final strategies. It changes only the lines that the starter wrote. A line that you wrote yourself stays as it is.
- A review adds no line for a column that a `when`, a transform or a subset names. The note says that the condition needs quotes first.
- A review keeps a shared key only while its columns have the same `hash` settings.
- The note on the column says why the line is there and that a condition on it needs quotes. A decimal column gets no line and needs none: `hash` reads its digits, so without decimal places it already has the token of the same ID stored as text.
- A new starter gives such a column other masked values than an older starter. A config that you already have does not change. If you pass the table to `run_pipeline` yourself, pass the column as text.
- `decoy_engine.plan.namespace_type_splits` names each number column and text column of two tables that share a namespace. It is the typed form of the plan warning `plan/namespace_key_types_differ`.
