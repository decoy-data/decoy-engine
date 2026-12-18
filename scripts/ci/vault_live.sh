#!/usr/bin/env bash
# Run the live Vault KV v2 tests against a pinned, checksum-verified `vault` dev server over TLS.
# A skipped test fails the run (pytest_must_not_skip.py). Used by the CI lane and by `vm-run`.
#
#   PY=/path/to/python scripts/ci/vault_live.sh [extra pytest args]
#
# The Vault CLI checksum is pinned here, so a swapped download fails before it runs.
set -euo pipefail

VAULT_VERSION="1.21.4"
HVAC_PIN="hvac==2.4.0"
PY="${PY:-python}"
export PATH="$HOME/.local/bin:$PATH"

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64)  PLATFORM="linux_amd64";  SHA="889b681990fe221b884b7932fa9c9dd0ee9811b9349554f1aa287ab63c9f3dae" ;;
  Linux-aarch64) PLATFORM="linux_arm64";  SHA="1104ef701aad16e104e2e7b4d2a02a6ec993237559343f3097ac63a00b42e85d" ;;
  Darwin-arm64)  PLATFORM="darwin_arm64"; SHA="c79012c1c8aedd682c68b5d9c89149030611c82da57f45383aef004b39a640d2" ;;
  Darwin-x86_64) PLATFORM="darwin_amd64"; SHA="a667be3cf56dd0f21a23ba26b47028d1f51b3ca61e71b0e29ceafef1c2a1dc3a" ;;
  *) echo "vault_live: unsupported platform" >&2; exit 2 ;;
esac

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

ZIP="$WORK/vault.zip"
curl -fsSL --retry 3 -o "$ZIP" \
  "https://releases.hashicorp.com/vault/${VAULT_VERSION}/vault_${VAULT_VERSION}_${PLATFORM}.zip"
echo "${SHA}  ${ZIP}" | sha256sum --check --status 2>/dev/null \
  || { echo "${SHA}  ${ZIP}" | shasum -a 256 --check --status; } \
  || { echo "vault_live: checksum mismatch" >&2; exit 3; }
unzip -q -o "$ZIP" -d "$WORK/bin"

# The pinned hvac extra is installed beside the test environment only when it is missing.
if ! "$PY" -c "import hvac" 2>/dev/null; then
  uv pip install --quiet --python "$PY" --target "$WORK/site" "$HVAC_PIN"
  export PYTHONPATH="$WORK/site${PYTHONPATH:+:$PYTHONPATH}"
fi

export DECOY_TEST_VAULT_BIN="$WORK/bin/vault"
"$PY" scripts/ci/pytest_must_not_skip.py -- tests/secret_providers/test_vault_live.py \
  -q -p no:cacheprovider "$@"
