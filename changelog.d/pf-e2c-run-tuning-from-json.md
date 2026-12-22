### Added (RunTuning.from_json, PF-E2c, 2026-12-22)

`RunTuning.from_json` builds a `RunTuning` from a decoded JSON object. It refuses a value that is not an object, an unknown field, and a value that is not a boolean, and its error never contains the offending key or value. The isolated worker and the audit replay scripts now use it, so the two readers can no longer disagree. The audit and bench scripts pass `tuning=` instead of the six run keywords.
