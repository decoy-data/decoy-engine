"""Live Vault KV v2 acceptance against a real server over TLS (AT-83-1).

The server is either one you provide:

  DECOY_TEST_VAULT_ADDR    e.g. https://127.0.0.1:8200
  DECOY_TEST_VAULT_TOKEN   its root token (used ONLY to provision fixtures; the workload client
                           below authenticates with a least-privilege token)
  DECOY_TEST_VAULT_CACERT  the CA file that signed its certificate (omit for a public CA)

or a throwaway dev server this module starts from ``DECOY_TEST_VAULT_BIN`` (a ``vault`` binary;
``scripts/ci/vault_live.sh`` fetches a pinned one and runs this file with zero skips allowed).
With neither, the module is skipped and the check is recorded as NOT RUN, never as a pass.
"""

from __future__ import annotations

import base64
import os

import pytest

hvac = pytest.importorskip("hvac")

ADDR = os.environ.get("DECOY_TEST_VAULT_ADDR")
ROOT = os.environ.get("DECOY_TEST_VAULT_TOKEN")
BINARY = os.environ.get("DECOY_TEST_VAULT_BIN")
pytestmark = pytest.mark.skipif(
    not ((ADDR and ROOT) or BINARY),
    reason="live Vault not provided (DECOY_TEST_VAULT_ADDR/TOKEN or DECOY_TEST_VAULT_BIN)",
)

from decoy_engine import run_mask_pipeline_chunked  # noqa: E402
from decoy_engine.keyprovider import MaskSecretError  # noqa: E402
from decoy_engine.secret_providers.vault import VaultKV2Provider  # noqa: E402
from tests._declared_schema import declared_schema  # noqa: E402
from tests.secret_providers._helpers import (  # noqa: E402
    ENGINE_VERSION,
    TouchedSource,
    keyed_config,
)
from tests.secret_providers._vault_dev import DevServer, dev_server  # noqa: E402

MOUNT = "decoy-f13"
POLICY = f"""
path "{MOUNT}/data/app" {{ capabilities = ["read"] }}
"""


@pytest.fixture(scope="module")
def server():
    if ADDR and ROOT:
        yield DevServer(addr=ADDR, token=ROOT, cacert=os.environ.get("DECOY_TEST_VAULT_CACERT", ""))
    else:
        assert BINARY
        with dev_server(BINARY) as started:
            yield started


@pytest.fixture(scope="module")
def vault(server):
    verify = server.cacert or True
    admin = hvac.Client(url=server.addr, token=server.token, verify=verify)
    if f"{MOUNT}/" not in admin.sys.list_mounted_secrets_engines()["data"]:
        admin.sys.enable_secrets_engine("kv", path=MOUNT, options={"version": "2"})
    key = base64.b64encode(b"L" * 40).decode()
    kv = admin.secrets.kv.v2
    for _ in range(3):
        kv.create_or_update_secret(path="app", secret={"key": key}, mount_point=MOUNT)
    kv.create_or_update_secret(path="other", secret={"key": key}, mount_point=MOUNT)
    admin.sys.create_or_update_policy("f13-reader", POLICY)
    token = admin.auth.token.create(policies=["f13-reader"], ttl="10m")["auth"]["client_token"]
    return admin, hvac.Client(url=server.addr, token=token, verify=verify)


def ref(path="app", version=3, field="key"):
    return f"vault://{MOUNT}/{path}?version={version}&field={field}&encoding=base64"


def run(vault_pair, registry, mask_ref, tmp_path):
    registry.register(VaultKV2Provider(vault_pair[1]))
    source = TouchedSource()
    cfg = keyed_config(tmp_path, mask_secret_ref=mask_ref)
    out = list(
        run_mask_pipeline_chunked(
            cfg,
            source,
            table="t",
            source_schema=declared_schema(cfg, "t"),
            engine_version=ENGINE_VERSION,
        )
    )
    return out, source


def test_exact_version_read_masks_deterministically(vault, registry, tmp_path):
    out, source = run(vault, registry, ref(), tmp_path)
    assert out and source.touched > 0


@pytest.mark.parametrize(
    "mask_ref, code",
    [
        (ref(path="other"), "secret_access_denied"),  # policy grants read on app only
        (ref(version=99), "secret_version_unavailable"),
        (ref(field="nope"), "secret_provider_unavailable"),
    ],
)
def test_denied_missing_and_malformed_fail_before_any_read(
    vault, registry, tmp_path, mask_ref, code
):
    registry.register(VaultKV2Provider(vault[1]))
    source = TouchedSource()
    cfg = keyed_config(tmp_path, mask_secret_ref=mask_ref)
    with pytest.raises(MaskSecretError) as info:
        list(
            run_mask_pipeline_chunked(
                cfg,
                source,
                table="t",
                source_schema=declared_schema(cfg, "t"),
                engine_version=ENGINE_VERSION,
            )
        )
    assert info.value.code == code and source.touched == 0


def test_deleted_and_destroyed_versions_are_unavailable_and_no_write_privilege(
    vault, registry, tmp_path
):
    admin, workload = vault
    admin.secrets.kv.v2.delete_secret_versions(path="app", versions=[1], mount_point=MOUNT)
    admin.secrets.kv.v2.destroy_secret_versions(path="app", versions=[2], mount_point=MOUNT)
    registry.register(VaultKV2Provider(workload))
    for version in (1, 2):
        cfg = keyed_config(tmp_path, mask_secret_ref=ref(version=version))
        with pytest.raises(MaskSecretError) as info:
            list(
                run_mask_pipeline_chunked(
                    cfg,
                    TouchedSource(),
                    table="t",
                    source_schema=declared_schema(cfg, "t"),
                    engine_version=ENGINE_VERSION,
                )
            )
        assert info.value.code == "secret_version_unavailable"
    with pytest.raises(hvac.exceptions.Forbidden):  # the workload token cannot write or list
        workload.secrets.kv.v2.create_or_update_secret(
            path="app", secret={"key": "x"}, mount_point=MOUNT
        )


def _run_with(provider, registry, tmp_path, mask_ref):
    registry.register(provider)
    source = TouchedSource()
    cfg = keyed_config(tmp_path, mask_secret_ref=mask_ref)
    out = list(
        run_mask_pipeline_chunked(
            cfg,
            source,
            table="t",
            source_schema=declared_schema(cfg, "t"),
            engine_version=ENGINE_VERSION,
        )
    )
    return out, source


def test_client_from_env_reads_over_tls_with_the_ca_file(server, vault, registry, tmp_path):
    from decoy_engine.secret_providers.vault import client_from_env

    if not server.cacert:
        pytest.skip("needs a private CA file")
    env = {
        "VAULT_ADDR": server.addr,
        "VAULT_TOKEN": vault[1].token,
        "VAULT_CACERT": server.cacert,
    }
    out, source = _run_with(VaultKV2Provider(client_from_env(env)), registry, tmp_path, ref())
    assert out and source.touched > 0


def test_a_certificate_that_is_not_trusted_fails_closed(server, vault, registry, tmp_path):
    """The workload client verifies against the system store, where the dev CA is absent."""
    if not server.cacert:
        pytest.skip("needs a private CA file")
    untrusted = hvac.Client(url=server.addr, token=vault[1].token, verify=True)
    with pytest.raises(MaskSecretError) as info:
        _run_with(VaultKV2Provider(untrusted), registry, tmp_path, ref())
    assert info.value.code == "secret_provider_unavailable"


def test_an_unreachable_server_is_unavailable_and_reads_nothing(registry, tmp_path):
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    dead = hvac.Client(url=f"https://127.0.0.1:{port}", token="x", verify=True)
    source = TouchedSource()
    registry.register(VaultKV2Provider(dead))
    cfg = keyed_config(tmp_path, mask_secret_ref=ref())
    with pytest.raises(MaskSecretError) as info:
        list(
            run_mask_pipeline_chunked(
                cfg,
                source,
                table="t",
                source_schema=declared_schema(cfg, "t"),
                engine_version=ENGINE_VERSION,
            )
        )
    assert info.value.code == "secret_provider_unavailable" and source.touched == 0


def test_a_server_that_never_answers_hits_the_time_limit(monkeypatch, registry, tmp_path):
    """A listener that accepts the TCP connection and stays silent must not hold the run."""
    import socket
    import time

    from decoy_engine.secret_providers import vault as vault_mod

    monkeypatch.setattr(vault_mod, "_TIMEOUT_SECONDS", 1)
    with socket.socket() as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen(1)
        stuck = hvac.Client(url=f"https://127.0.0.1:{silent.getsockname()[1]}", token="x")
        started = time.monotonic()
        with pytest.raises(MaskSecretError) as info:
            _run_with(VaultKV2Provider(stuck), registry, tmp_path, ref())
        elapsed = time.monotonic() - started
    assert info.value.code == "secret_provider_unavailable"
    assert elapsed < 8
