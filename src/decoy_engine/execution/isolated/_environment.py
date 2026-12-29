"""The environment of the child process of an isolated run and of the memory probe.

The child gets the variables of one table and no others, so a credential that the job does not name
stays in the parent. The parent publishes the output, so a target adds nothing. A source adds the
variables of its client: the child checks the columns of every source of the config again, and it
opens a cloud object for that, also when the caller handed the table over.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator, Mapping
from typing import Any

from decoy_engine.config._post_scan import post_scan_sources
from decoy_engine.keyprovider import MaskSecretError
from decoy_engine.profiling.model_pack.provenance import SIGNING_KEY_ENV
from decoy_engine.secret_providers import parse_ref

__all__ = ["ALWAYS", "PASSED_ON", "child_environment"]

ALWAYS = "always"

_NETWORK = {
    "HTTP_PROXY": "the way to the store in a network with a proxy",
    "HTTPS_PROXY": "the way to the store in a network with a proxy",
    "ALL_PROXY": "the way to the store in a network with a proxy",
    "NO_PROXY": "the way to the store in a network with a proxy",
    "http_proxy": "the spelling that most tools read",
    "https_proxy": "the spelling that most tools read",
    "all_proxy": "the spelling that most tools read",
    "no_proxy": "the spelling that most tools read",
    "SSL_CERT_FILE": "the certificates of a company network or a private store",
    "SSL_CERT_DIR": "the certificates of a company network or a private store",
    "REQUESTS_CA_BUNDLE": "the certificates of a company network or a private store",
    "CURL_CA_BUNDLE": "the certificates of a company network or a private store",
}

# When -> name -> why the child needs it. A name that ends in `*` stands for every name that starts
# so. `ALWAYS` goes to every child, any other key to a job with a source of that type.
PASSED_ON: Mapping[str, Mapping[str, str]] = {
    ALWAYS: {
        "PATH": "the system finds shared libraries and tools with it",
        "HOME": "libraries keep their per-user settings and caches there",
        "USERPROFILE": "the same folder on Windows",
        "SYSTEMROOT": "Python does not start on Windows without it",
        "PYTHON*": "the settings of the interpreter, such as where it finds the engine",
        "LD_LIBRARY_PATH": "the loader finds shared libraries with it",
        "LD_PRELOAD": "a preloaded allocator changes the memory that the probe measures",
        "DYLD_*": "the same two settings on macOS",
        "TMPDIR": "the folder for temporary files",
        "TEMP": "the folder for temporary files",
        "TMP": "the folder for temporary files",
        "LANG": "the locale",
        "LANGUAGE": "the locale",
        "LC_*": "the locale",
        "TZ": "the time zone",
        "MALLOC_*": "allocator settings change the memory that the probe measures",
        "GLIBC_TUNABLES": "allocator settings change the memory that the probe measures",
        "ARROW_*": "settings of the Arrow library: threads, memory and CPU features",
        "OPENBLAS_CORETYPE": "the CPU features that numpy may use",
        "NPY_DISABLE_CPU_FEATURES": "the CPU features that numpy may use",
        "DECOY_ML_DISABLED": "switches the model detectors of the post-scan off",
        "DECOY_PACK_REQUIRE_SIGNATURE": "the post-scan may load a signed model pack only",
        "DECOY_NATIVE_MASK_THREAD_KNEE": "the native companion chooses its thread count with it",
    },
    "s3": {
        "AWS_*": "credentials, region, profile and endpoint of the AWS client",
        **_NETWORK,
    },
    "gcs": {
        "GOOGLE_APPLICATION_CREDENTIALS": "the credentials file of the Google client",
        "GOOGLE_CLOUD_*": "the project, the quota project and the domain of the Google client",
        "GCLOUD_PROJECT": "the project, in its older spelling",
        "GOOGLE_API_*": "the client certificate settings of the Google client",
        "GOOGLE_AUTH_*": "the sign-in settings of the Google client",
        "CLOUDSDK_*": "the folder and the settings of the gcloud sign-in",
        "APPDATA": "the folder of the gcloud sign-in on Windows",
        "GCE_METADATA_*": "the sign-in of a Google machine",
        "NO_GCE_CHECK": "the sign-in of a Google machine",
        "STORAGE_EMULATOR_HOST": "the address of a local store",
        **_NETWORK,
    },
}


def _is_passed_on(name: str, when: str = ALWAYS) -> bool:
    return any(
        name.startswith(entry[:-1]) if entry.endswith("*") else name == entry
        for entry in PASSED_ON.get(when, ())
    )


def _sources_of(config: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    sources = config.get("sources")
    found = sources.values() if isinstance(sources, Mapping) else ()
    return [source for source in found if isinstance(source, Mapping)]


def _references(config: Mapping[str, Any]) -> Iterator[Any]:
    """The values of the job that may name a variable: its mask secret and those of its sources."""
    settings = config.get("global_settings")
    if isinstance(settings, Mapping):
        yield settings.get("mask_secret_ref")
    for source in _sources_of(config):
        yield from source.values()


def _named_by(config: Mapping[str, Any]) -> set[str]:
    """The variables that this job itself asks for."""
    names: set[str] = set()
    for text in _references(config):
        if isinstance(text, str) and text.startswith("env:"):
            with contextlib.suppress(MaskSecretError):  # the child refuses a malformed reference
                names.add(parse_ref(text).locator)
    if "classifier" in post_scan_sources(config):
        # The classifier is a model pack, and this key checks its signature.
        names.add(SIGNING_KEY_ENV)
    return names


def child_environment(config: Mapping[str, Any]) -> dict[str, str]:
    """The variables of this process that the child that runs `config` gets. The caller adds the
    allocator limits and the marker of a child."""
    named = _named_by(config)
    when = {ALWAYS, *(str(source.get("type")) for source in _sources_of(config))}
    return {
        name: value
        for name, value in os.environ.items()
        if name in named or any(_is_passed_on(name, key) for key in when)
    }
