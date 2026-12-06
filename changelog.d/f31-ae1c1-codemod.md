### Added (SafeText literal codemod, F31-AUDIT AE1c1, 2026-12-06)

A dev script, `scripts/dev/codemods/safe_text_const.py`, finds engine errors of a simple class that
are built with a string literal and wraps the literal in `SafeText.const(...)`. It has a `check`
mode and an `apply` mode, checks every file before it writes it, and is not run on `src/` yet. No
engine behavior changes.
