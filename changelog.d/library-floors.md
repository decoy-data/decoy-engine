Breaking: the engine needs `pandas` 2.3.3, `polars` 1.42.0 and `pyarrow` 24.0.0 or later; upgrade an older one.

### Changed (library versions, LOCK-PARITY, 2027-01-01)

The engine needs pandas 2.3.3, polars 1.42.0 and pyarrow 24.0.0 or later, the oldest versions it is
now tested with. It is tested with the library versions the command line installs, pyarrow 26.0.1
among them.
A config error of a type that pydantic 2.14 added now says what is wrong, not only that the value
is not valid.
