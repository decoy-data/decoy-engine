Breaking: `CAP_DRY_RUN`, `CAP_INTROSPECTION`, `CAP_MULTIPART`, `CAP_RESUMABLE`, `CAP_SIGNED_URL`, `CAP_STREAMING`, `SDK_VERSION`, `CheckResult`, `ConnectorConfig`, `FileMeta`, `FileSink`, `FileSource` and `WriteResult` are no longer importable from `decoy_engine`; import them from `decoy_engine.sdk`

### Removed (connector SDK root re-exports, PROP-SURFACE-W2, 2026-12-05)

Experimental: the 13 connector SDK names above leave the `decoy_engine` root. They stay in `decoy_engine.sdk` with the same
objects and behavior. `PermanentError`, `TransientError` and `ConnectorError` stay at the root. The CLI and platform do not
import these names from the root.
