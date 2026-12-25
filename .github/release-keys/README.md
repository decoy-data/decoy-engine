# Release public key (native companion wheels)

`decoy-release-key.pub.pem` is the engine's copy of the Decoy release public key:
the Ed25519 key whose private half (`DECOY_RELEASE_KEY_PEM`, an environment secret
of the `native-release` GitHub Environment) signs every companion wheel and the
`SHA256SUMS` manifest in `.github/workflows/native-companion-release.yml`.

It is a PIN, not a convenience: the release job verifies every `.sig` against THIS
file (`scripts/release/native_release_checks.sh verify-signatures`), and first
asserts the secret's public half equals it (`assert-key-matches`), so the job never
signs with any other key. A key derived from the secret inside the job would prove
nothing. Installers accept the signatures only if the CLI ships this same key.

## Fingerprint

SHA-256 of the key in DER form (SubjectPublicKeyInfo):

    26c86dcc52f508e49bc98abed32e1887ecc439b28d2c5ec85b47bc3ea06f3058

To compare a copy you were given, run this and check that the output matches:

    openssl pkey -pubin -in decoy-release-key.pub.pem -outform DER | openssl dgst -sha256

The CLI repo holds its own copy in `src/decoy/distribution/release_key.pub.pem`.
Both copies must be this key.

The script refuses a pin file that holds the old `__DECOY_RELEASE_PUBLIC_KEY__`
placeholder, a private key, a key that is not Ed25519, or anything besides the one
public key. The test suite also checks the key against the fingerprint above, so a
key change updates both in the same commit.

## GitHub setup

Release policy requires all of these in the repository settings. The workflow cannot
check them, and without the reviewer or the tag limits a run can still sign. Confirm
them before pushing a release tag.

- A `native-release` Environment with the secret `DECOY_RELEASE_KEY_PEM` and a
  required reviewer.
- Under the Environment's deployment branches and tags, a rule `native-v*` of type
  **tag**. A branch rule with the same name does not match a tag run, and GitHub
  refuses the signing job.
- A tag ruleset on `refs/tags/native-v*` that limits who can create, move or
  delete a release tag.

The release tag is `native-v<version>`, where `<version>` is the version in
`decoy-engine-native/pyproject.toml` and `Cargo.toml`, on a commit that `main`
contains.
