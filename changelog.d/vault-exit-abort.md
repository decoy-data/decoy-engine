### Fixed (vault open no longer aborts at exit, VAULT-EXIT-ABORT, 2026-12-11)

Opening a vault, for example with `decoy report vault`, no longer crashes the process at exit some of the time after the output is complete.
