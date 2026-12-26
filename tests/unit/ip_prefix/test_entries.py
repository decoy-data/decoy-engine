"""T4e: every entry that compiles refuses a bad `ip_prefix` config before it reads a source."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.plan import PlanCompileError
from tests.unit.email_mask.test_entries import _chunked, _Chunks, _native_chunked, _pipeline
from tests.unit.ip_prefix._support import REFUSED_JOBS, RELATIONSHIP

# The declared-cast boundary of a run reads these lone keys before the plan rules do.
_CAST_CODE = {
    "column error_policy": "declared_cast_contract_invalid",
    "column output_format": "declared_cast_format_unknown",
    "column sentinel_to_null": "declared_cast_contract_invalid",
}

# A relationship whose `ip_prefix` end is not on the chunked table ends elsewhere than in the
# chunk-safety gate: the plan rule, or the gate on the relationship itself.
_PARENT_CHUNKED_CODE = {
    "self reference": "chunked_fk_orphan_policy_not_remap",
}


_PIPELINE = ("full_frame", "sequential", "auto", "stream")
_CHUNKED = {"chunked": _chunked, "native chunked": _native_chunked}


@pytest.mark.parametrize("mode", _PIPELINE)
@pytest.mark.parametrize(
    ("name", "config", "code"),
    [case[:3] for case in REFUSED_JOBS],
    ids=[case[0] for case in REFUSED_JOBS],
)
def test_the_pipeline_refuses_before_it_reads(
    mode: str, name: str, config: dict[str, Any], code: str
) -> None:
    with pytest.raises(PlanCompileError) as caught:
        _pipeline(mode)(config)
    assert str(caught.value.code) == _CAST_CODE.get(name, code).removeprefix("plan.")


@pytest.mark.parametrize("entry", sorted(_CHUNKED))
@pytest.mark.parametrize(
    ("name", "config", "code"),
    [case[:3] for case in REFUSED_JOBS],
    ids=[case[0] for case in REFUSED_JOBS],
)
def test_a_chunked_entry_refuses_before_any_output(
    entry: str, name: str, config: dict[str, Any], code: str
) -> None:
    chunks = _Chunks(config["tables"][0])
    with pytest.raises(PlanCompileError) as caught:
        _CHUNKED[entry](config, chunks)
    # A masked table that runs `ip_prefix` is refused by the chunk-safety gate, with no chunk
    # pulled. A table that does not is compiled after its first chunk, where the rule applies.
    columns = config["tables"][0]["columns"]
    runs_it = any(c["strategy"] in ("ip_prefix", "nested") for c in columns)
    expected = _CAST_CODE.get(name, "strategy_not_chunk_safe") if runs_it else RELATIONSHIP
    expected = _PARENT_CHUNKED_CODE.get(name, expected)
    assert str(caught.value.code) == expected.removeprefix("plan.")
    assert chunks.read is not runs_it
