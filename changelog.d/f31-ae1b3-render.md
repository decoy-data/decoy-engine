### Added (Safe failure renderer, F31 AE1b3, 2026-12-06)

`decoy_engine.safe_output` exports `render_failure` and `safe_text_of`. `render_failure(exc)`
returns `SafeText` made from a registry summary, the text a `DecoyError` was raised with, or a
closed label. `DecoyError` keeps an exact `SafeText` first argument; `str(exc)`, `args` and the
default pickle do not change.

### Changed (Unknown reason text, F31 AE1b3, 2026-12-06)

`UnknownReasonError` from `get_reason` now reads `unknown reason` and no longer repeats the
namespace and code it was given. The subset collision error names the source, not its path.
