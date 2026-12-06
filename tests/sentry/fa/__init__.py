"""Static scanning library behind the file-access sentries (docs/security/file-access-policy.md).

Built on the stdlib `ast`, not on a third-party def-use library: the sentries are test-only and
this keeps the dependency set (and the certified DP profile's pinned fingerprint) unchanged.

The thread and pool rule here (every task goes through `run_in_context`) carries two things: the
file-access policy and the run's native thread budget (`_run_threads`). A worker thread does not
inherit either ContextVar, so a bare `executor.map` would run with no policy and no budget.
"""
