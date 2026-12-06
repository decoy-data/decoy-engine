### Changed (bounded SFTP reads, F25 G7-2, 2026-12-05)

`SFTPFileSource.open` now reads at most 1 MiB per request and never past the size it saw at
open. It pins the file to the open handle (size, mtime and type) and fails with kind
`source_changed` if the file changes during the read. A FIFO, device or directory is refused
before it is opened. Each channel wait times out after 60 seconds as a transient error.

Every SFTP failure now leaves with fixed text and a kind (`not_found`, `access_denied`,
`credentials`, `host_key_rejected`, `transient`, `source_changed`, `unexpected`). Server and
library text is no longer copied into the message or chained as the cause.
