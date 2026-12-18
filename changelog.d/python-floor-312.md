Breaking: the supported Python is now 3.12 only (`requires-python` is `>=3.12,<3.13`); installs on 3.10 and 3.11 refuse

### Changed (Python floor raised to 3.12, PY-FLOOR, 2026-12-11)

The release bundle ships CPython 3.12.16, so the tests, the lock and the certified DP rows now run
on the same interpreter (decided 2026-12-11). The ruff, black and mypy targets, the classifiers, the
CI matrices and the docs follow. `uv.lock` is re-resolved to the bundle's pins except
`python-dateutil` and `markdown-it-py`, which the cloud and docs extras cap. `3.12.16.final` joins
the certified DP rows; the `3.10.20.final` rows stay so snapshots recorded earlier still validate.
The Parquet byte pins in the stream tests hash the data read back from the file, not the file, so
they no longer move with the pyarrow version that wrote it.
