### Changed (engine errors carry their literal message as safe text, F31-AUDIT AE1c2, 2026-12-09)

Engine errors of nine simple classes now carry their literal message as safe text, so
`render_failure` prints the message or the registry summary instead of only a label. No message
text changed: `str(exc)`, `args` and the default pickle are the same. A sentry fails the build on
any new unwrapped literal message of a simple engine error.
