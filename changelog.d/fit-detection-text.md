### Added (a fit can detect on the text of the file, FIT-DETECTION-TEXT, 2026-12-27)

`distribution_snapshot_document` takes the optional `detection_text`: the same table with every cell as
text. The detectors read only that frame and the statistics read only `df`, in one pass. A column the
detectors recognise is withheld whatever its type in `df`. The two frames hold the same columns and
rows, or the call raises a `ValueError`. See `docs/distribution-integrity/snapshot-and-fidelity.md`.
