### Changed (Profile reads widen a far date or time, DATE-SHIFT-TYPED S1b-2b, 2026-12-01)

Profile reads now widen a far date or a nanosecond time that pandas cannot hold, for every Parquet reader (local, S3, GCS), resident tables, and both bounded and full residency. The column profiles with the same fields as an in-range twin. The bounded-Parquet recovery path (`profile.arrow.recover_temporal_profile`) is removed; widening covers every case it handled. A nanosecond time outside one day is still refused with `source_column_unrepresentable`. Execution conversions do not widen.

Breaking: the engine now needs pandas 2.0 or later (was 1.5).
