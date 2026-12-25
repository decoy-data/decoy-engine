### Changed (native companion release public key, KEY-PIN-ENGINE, 2026-12-25)

The pinned release public key in `.github/release-keys/` is now the real Ed25519 key, in place
of the placeholder. Its SHA-256 fingerprint is in the README beside it. The release script now
also refuses a pin file that does not parse, holds a private key, is not Ed25519, or holds
anything besides the one public key.
