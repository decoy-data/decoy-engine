### Added (a fit can detect on the text of the file, FIT-DETECTION-TEXT, 2026-12-27)

`distribution_snapshot_document` takes the optional `detection_text`: the same table with every cell as
text. The statistics read only `df`. A column is withheld when a detector knows its text or its typed
form; a number written with two or more decimals is an amount, and its text decides. The two frames hold the same columns and
rows, or the call raises a `ValueError`. See `docs/distribution-integrity/snapshot-and-fidelity.md`.
