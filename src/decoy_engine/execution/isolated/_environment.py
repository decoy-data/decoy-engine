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

# When -> name -> why the child needs it. The names are exact, because a service can keep a secret
# under a name that starts like one of these. Only `AWS_*` stands for every name that starts so: they
# are all settings of the AWS client. `ALWAYS` goes to every child, any other key to a job with a source of that type.
PASSED_ON: Mapping[str, Mapping[str, str]] = {
    ALWAYS: {
        "PATH": "the system finds shared libraries and tools with it",
        "HOME": "libraries keep their per-user settings and caches there",
        "USERPROFILE": "the same folder on Windows",
        "SYSTEMROOT": "Python does not start on Windows without it",
        "PYTHONPATH": "where the interpreter finds the engine",
        "PYTHONHOME": "where the interpreter finds its own library",
        "PYTHONPLATLIBDIR": "where the interpreter finds its own library",
        "PYTHONUSERBASE": "the folder of packages that a user installed",
        "PYTHONNOUSERSITE": "leaves the packages of the user out",
        "PYTHONSAFEPATH": "leaves the current folder out of the module search",
        "PYTHONDONTWRITEBYTECODE": "no compiled files beside the modules",
        "PYTHONPYCACHEPREFIX": "the folder of the compiled files",
        "PYTHONHASHSEED": "the order of a set of texts",
        "PYTHONUTF8": "the text encoding of the interpreter",
        "PYTHONIOENCODING": "the text encoding of its output",
        "PYTHONCOERCECLOCALE": "the text encoding of the interpreter",
        "PYTHONINTMAXSTRDIGITS": "the longest whole number that Python reads from text",
        "PYTHONTZPATH": "where Python finds the time zone files",
        "PYTHONWARNINGS": "which warnings are shown",
        "PYTHONUNBUFFERED": "its output arrives at once",
        "PYTHONFAULTHANDLER": "the trace of a crash",
        "PYTHONOPTIMIZE": "asserts and docstrings of the modules",
        "PYTHONMALLOC": "allocator settings change the memory that the probe measures",
        "LD_LIBRARY_PATH": "the loader finds shared libraries with it",
        "LD_PRELOAD": "a preloaded allocator changes the memory that the probe measures",
        "DYLD_LIBRARY_PATH": "the same settings on macOS",
        "DYLD_FALLBACK_LIBRARY_PATH": "the same settings on macOS",
        "DYLD_INSERT_LIBRARIES": "the same settings on macOS",
        "TMPDIR": "the folder for temporary files",
        "TEMP": "the folder for temporary files",
        "TMP": "the folder for temporary files",
        "LANG": "the locale",
        "LANGUAGE": "the locale",
        "LC_ALL": "the locale",
        "LC_CTYPE": "the locale",
        "LC_COLLATE": "the locale",
        "LC_NUMERIC": "the locale",
        "LC_TIME": "the locale",
        "LC_MONETARY": "the locale",
        "LC_MESSAGES": "the locale",
        "TZ": "the time zone",
        "TZDIR": "where the system finds the time zone files",
        "MALLOC_CONF": "allocator settings change the memory that the probe measures",
        "MALLOC_MMAP_MAX_": "allocator settings change the memory that the probe measures",
        "MALLOC_MMAP_THRESHOLD_": "allocator settings change the memory that the probe measures",
        "MALLOC_TOP_PAD_": "allocator settings change the memory that the probe measures",
        "MALLOC_TRIM_THRESHOLD_": "allocator settings change the memory that the probe measures",
        "GLIBC_TUNABLES": "allocator settings change the memory that the probe measures",
        "ARROW_DEBUG_MEMORY_POOL": "allocator settings change the memory that the probe measures",
        "ARROW_IO_THREADS": "the threads that Arrow reads with",
        "ARROW_USER_SIMD_LEVEL": "the CPU features that Arrow may use",
        "NUMEXPR_NUM_THREADS": "the threads of numexpr, which pandas calculates with",
        "NUMEXPR_MAX_THREADS": "the threads of numexpr, which pandas calculates with",
        "POLARS_MAX_THREADS": "the threads of polars",
        "OPENBLAS_CORETYPE": "the CPU features that numpy may use",
        "NPY_DISABLE_CPU_FEATURES": "the CPU features that numpy may use",
        "DECOY_ML_DISABLED": "switches the model detectors of the post-scan off",
        "DECOY_PACK_REQUIRE_SIGNATURE": "the post-scan may load a signed model pack only",
        "DECOY_NATIVE_MASK_THREAD_KNEE": "the native companion chooses its thread count with it",
    },
    "s3": {
        "AWS_*": "credentials, region, profile and endpoint of the AWS client",
        "BOTO_CONFIG": "the credentials file of the AWS client, in its older form",
        "BOTO_EXPERIMENTAL__ADD_PROXY_HOST_HEADER": "a proxy that asks for the name of the store",
        **_NETWORK,
    },
    "gcs": {
        "GOOGLE_APPLICATION_CREDENTIALS": "the credentials file of the Google client",
        "GOOGLE_EXTERNAL_ACCOUNT_ALLOW_EXECUTABLES": "lets a credentials file name a sign-in program",
        "GOOGLE_CLOUD_PROJECT": "the project",
        "GCLOUD_PROJECT": "the project, in its older spelling",
        "GOOGLE_CLOUD_QUOTA_PROJECT": "the project that pays for the requests",
        "GOOGLE_CLOUD_UNIVERSE_DOMAIN": "the domain of the Google services",
        "GOOGLE_API_USE_CLIENT_CERTIFICATE": "the client certificate of the Google client",
        "GOOGLE_API_USE_MTLS_ENDPOINT": "the client certificate of the Google client",
        "GOOGLE_API_CERTIFICATE_CONFIG": "the client certificate of the Google client",
        "CLOUDSDK_CONTEXT_AWARE_USE_CLIENT_CERTIFICATE": "the client certificate of the Google client",
        "CLOUDSDK_CONTEXT_AWARE_CERTIFICATE_CONFIG_FILE_PATH": "the client certificate of the Google client",
        "GOOGLE_API_ENABLE_RUNTIME_BOUND_TOKEN": "how the sign-in token is bound",
        "GOOGLE_API_PREVENT_AGENT_TOKEN_SHARING_FOR_GCP_SERVICES": "how the sign-in token is bound",
        "GOOGLE_AUTH_TRUST_BOUNDARY_ENABLED": "the regions that a sign-in is valid for",
        "GOOGLE_SDK_EXPERIMENTAL_PYTHON_REGIONAL_ACCESS_BOUNDARY_LOOKUP_ENABLED": "the regions that a sign-in is valid for",
        "CLOUDSDK_CONFIG": "the folder of the gcloud sign-in",
        "APPDATA": "the folder of the gcloud sign-in on Windows",
        "GCE_METADATA_HOST": "the sign-in of a Google machine",
        "GCE_METADATA_ROOT": "the sign-in of a Google machine",
        "GCE_METADATA_IP": "the sign-in of a Google machine",
        "GCE_METADATA_TIMEOUT": "the sign-in of a Google machine",
        "GCE_METADATA_DETECT_RETRIES": "the sign-in of a Google machine",
        "GCE_METADATA_MTLS_MODE": "the sign-in of a Google machine",
        "NO_GCE_CHECK": "the sign-in of a Google machine",
        "NETRC": "the file with the password of a sign-in address",
        "STORAGE_EMULATOR_HOST": "the address of a local store",
        "API_ENDPOINT_OVERRIDE": "the address of the store",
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
    """The fields of the job that hold a secret reference: its mask secret, and the credentials of
    each source."""
    settings = config.get("global_settings")
    if isinstance(settings, Mapping):
        yield settings.get("mask_secret_ref")
    for source in _sources_of(config):
        yield source.get("credentials_ref")


def _named_by(config: Mapping[str, Any]) -> set[str]:
    """The variables that this job itself asks for."""
    names: set[str] = set()
    for reference in _references(config):
        with contextlib.suppress(MaskSecretError):  # the child refuses a malformed reference
            parsed = parse_ref(reference)
            if parsed.scheme == "env":
                names.add(parsed.locator)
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
