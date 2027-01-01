Breaking: the engine needs `pandas` 2.3.3, `polars` 1.44.2, `pyarrow` 26.0.1 and `pydantic` 2.14.4 or later; upgrade an older one.

### Changed (library versions, LOCK-PARITY, 2027-01-01)

The engine needs pandas 2.3.3, polars 1.44.2, pyarrow 26.0.1 and pydantic 2.14.4 or later, the
versions it is tested with and the command line installs.
A config error of a type that pydantic 2.14 added now says what is wrong, not only that the value
is not valid.
