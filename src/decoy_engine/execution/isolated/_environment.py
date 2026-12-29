"""The environment of the child process of an isolated run and of the memory probe.

The child gets the variables of one table and no others, so a credential that the job does not name
stays in the parent. The parent reads the sources, hands them over as files and publishes the output:
the child opens no cloud and no database client, and it needs no credential of one.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Mapping
from typing import Any

from decoy_engine.execution._isolated_common import CAPPED_ENV, ISOLATED_WORKER_ENV
from decoy_engine.keyprovider import MaskSecretError
from decoy_engine.profiling.model_pack.provenance import SIGNING_KEY_ENV
from decoy_engine.secret_providers import parse_ref

__all__ = ["PASSED_ON", "child_environment"]

# Name -> why the child needs it. A name that ends in `*` stands for every name that starts so.
PASSED_ON: Mapping[str, str] = {
    "PATH": "the system finds shared libraries and tools with it",
    "HOME": "libraries keep their per-user settings and caches there",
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
}


def _is_passed_on(name: str) -> bool:
    return name in PASSED_ON or any(
        entry.endswith("*") and name.startswith(entry[:-1]) for entry in PASSED_ON
    )


def _named_by(config: Mapping[str, Any]) -> set[str]:
    """The variables that this job itself asks for."""
    names: set[str] = set()
    settings = config.get("global_settings")
    text = settings.get("mask_secret_ref") if isinstance(settings, Mapping) else None
    if isinstance(text, str) and text.startswith("env:"):
        with contextlib.suppress(MaskSecretError):  # the child refuses a malformed reference
            names.add(parse_ref(text).locator)
    post_scan = config.get("post_scan")
    if isinstance(post_scan, Mapping) and "classifier" in (post_scan.get("detectors") or ()):
        # The classifier is a model pack, and this key checks its signature.
        names.add(SIGNING_KEY_ENV)
    return names


def child_environment(config: Mapping[str, Any]) -> dict[str, str]:
    """The environment for the child that runs `config`: `PASSED_ON`, the variables the job names,
    the allocator limits (read at startup, so they are set here) and the marker that stops a child
    from starting another one."""
    named = _named_by(config)
    kept = {
        name: value for name, value in os.environ.items() if name in named or _is_passed_on(name)
    }
    return {**kept, **CAPPED_ENV, ISOLATED_WORKER_ENV: "1"}
