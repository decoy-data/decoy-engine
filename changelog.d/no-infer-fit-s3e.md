### Added (declared timestamp formats, NO-INFER-FIT-S3E, 2026-12-23)

Three declared-casting formats parse and write timestamps from a declared layout: `timestamp/iso8601/v1`, `timestamp/strptime/v1` and `timestamp/strftime/v1`. A value is a `datetime` at microsecond resolution, naive without a zone and fixed-offset aware with `Z`, `%z`, `%:z` or `%#z`. The optional fraction `%.f` is one to six digits. A bad cell gives the new reason code `runtime/declared_timestamp_invalid`.

The formats are for callers of `compile_parser` and `compile_formatter`. No pipeline config accepts them. `arrow_type_for_spec` now raises for an unknown logical type instead of returning `date32`.
