"""Run `decoy` with a read-only hook that saves the engine's quality_metrics to a file.

Usage: DECOY_HOOK_DUMP=/path/qm.json python hook_run.py run job.decoy --json

The hook wraps `decoy._native_gate.classify_route`, writes its `quality_metrics` argument, then
calls the original. No product code is changed. The dump holds the per-column backend keys
(`sequential_<strategy>`, `out_of_core_<strategy>`), the `execution` block and the timings.
Nothing in the dump is cell data; it is the same metrics block the engine already builds.
"""
from __future__ import annotations

import json
import os
import sys

from decoy import _native_gate

_orig = _native_gate.classify_route


def _hooked(*, chunked, any_generate, quality_metrics):
    path = os.environ.get("DECOY_HOOK_DUMP")
    if path:
        with open(path, "w") as fh:
            json.dump({"chunked": chunked, "any_generate": any_generate,
                       "quality_metrics": quality_metrics}, fh, default=str, indent=1)
    return _orig(chunked=chunked, any_generate=any_generate, quality_metrics=quality_metrics)


_native_gate.classify_route = _hooked

# Second read-only hook: record the router's own inputs (out-of-core admission, byte estimate,
# probe) so a route choice can be explained. Written next to the quality_metrics dump.
_SIGNALS: dict = {}


def _wrap_signal(mod, name):
    orig = getattr(mod, name)

    def inner(*a, **kw):
        out = orig(*a, **kw)
        _SIGNALS[name] = repr(out)[:400]
        path = os.environ.get("DECOY_HOOK_DUMP")
        if path:
            with open(path + ".signals", "w") as fh:
                json.dump(_SIGNALS, fh, indent=1)
        return out

    setattr(mod, name, inner)


try:
    from decoy_engine.execution import _pipeline_routing_signals as _sig

    for _n in ("out_of_core_routing_signals", "admission_signals"):
        _wrap_signal(_sig, _n)
    from decoy_engine.execution.out_of_core import _compat as _oc

    _orig_compat = _oc.check_out_of_core_compatibility

    def _compat_wrap(*a, **kw):
        out = _orig_compat(*a, **kw)
        # code and message carry table and column names (identifiers), never cell values
        _SIGNALS["ooc_rejections"] = [[r.code, r.message[:300]] for r in out.rejections][:12]
        path = os.environ.get("DECOY_HOOK_DUMP")
        if path:
            with open(path + ".signals", "w") as fh:
                json.dump(_SIGNALS, fh, indent=1)
        return out

    _oc.check_out_of_core_compatibility = _compat_wrap
except Exception:  # noqa: BLE001 the hook must never break a run
    pass

if __name__ == "__main__":
    from decoy.__main__ import app

    sys.argv[0] = "decoy"
    app()
