### Fixed (pool-quality spool file mode, BD-E1, 2026-11-30)

The temporary spool file that the pool-quality check writes is now created with mode 0600, whatever the umask. The private-file sentry now accepts writes that go through `open_private` or `precreate_private` in one function body, and its baseline lost the rows that rule covers.
