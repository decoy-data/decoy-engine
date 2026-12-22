"""Audit boundary adapter: a recorded spec's `run_kwargs` -> the kwargs `run_pipeline` takes.

Audit specs are JSON and stay JSON, so the six rollout switches arrive either as their legacy
keywords (`use_probe_routing`, `unified_slice_enabled`, ...) or as a `tuning` object. Each runner
reads its spec once through `normalize_run_kwargs`, calls the engine with the result, and writes
the original JSON kwargs to its evidence. `oracle_run_kwargs` is the pandas-oracle leg.

The keyword for each switch is the `run_keyword` metadata of the matching `RunTuning` field, the
same table the engine reads, so the two cannot drift. Nothing here imports engine internals.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

from decoy_engine import RunTuning

_KEYWORD_META = "run_keyword"
_LEGACY_TO_FIELD = {f.metadata[_KEYWORD_META]: f.name for f in dataclasses.fields(RunTuning)}


def _tuning_from_json(raw: object) -> RunTuning | None:
    """A JSON `tuning` value: null, or an object naming known fields with boolean values."""
    if raw is None:
        return None
    if isinstance(raw, RunTuning):
        return raw
    names = {f.name for f in dataclasses.fields(RunTuning)}
    if not isinstance(raw, dict) or not set(raw) <= names:
        raise ValueError("`tuning` must be an object of known RunTuning fields")
    if any(type(value) is not bool for value in raw.values()):
        raise ValueError("every `tuning` field must be a boolean")
    return RunTuning(**raw)


def normalize_run_kwargs(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Call kwargs for one spec: legacy switches or a JSON tuning object become one `RunTuning`.

    Unrelated kwargs pass through. `raw` is not changed. Giving both a `tuning` object and a
    legacy switch is refused, as the engine refuses it. Errors never carry the values.
    """
    call = {key: value for key, value in raw.items() if key not in _LEGACY_TO_FIELD}
    switches = {_LEGACY_TO_FIELD[key]: raw[key] for key in raw if key in _LEGACY_TO_FIELD}
    if "tuning" in call and switches:
        raise ValueError("pass either `tuning` or the legacy switches, not both")
    if switches:
        if any(type(value) is not bool for value in switches.values()):
            raise ValueError("every legacy switch must be a boolean")
        call["tuning"] = RunTuning(**switches)
    elif "tuning" in call:
        tuning = _tuning_from_json(call["tuning"])
        if tuning is None:
            del call["tuning"]
        else:
            call["tuning"] = tuning
    return call


def oracle_run_kwargs(call_kwargs: Mapping[str, Any]) -> dict[str, Any]:
    """The oracle leg's kwargs: the same call with only `unified_slice` off."""
    existing = call_kwargs.get("tuning") or RunTuning()
    return {**call_kwargs, "tuning": dataclasses.replace(existing, unified_slice=False)}
