"""KEY-ONE E1 (AT-E8a, E8b, E8d, E8e, E14 seed half): `seed` is optional and means seed 0."""

from __future__ import annotations

import copy
import dataclasses
import warnings
from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.contracts.job_seed import DEFAULT_SEED
from decoy_engine.execution import run_pipeline
from decoy_engine.plan import compile_plan
from decoy_engine.profile import profile_source
from tests._declared_schema import declare_rest
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit._dps_helpers import compile_and_generate, empty_profile


def _generate_config(seed: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": 2,
        "global_settings": dict(seed),
        "sources": {},
        "tables": [
            {
                "name": "customers",
                "row_count": 20,
                "generate_columns": [
                    {"name": "id", "type": "sequence", "start": 1, "step": 1},
                    {"name": "u", "type": "faker", "faker_type": "uuid4"},
                    {"name": "n", "type": "faker", "faker_type": "random_int"},
                ],
            }
        ],
        "targets": {"customers": {"type": "file", "format": "csv", "path": "out.csv"}},
    }


def _mask_config(seed: dict[str, Any], tmp_path: Path, *, position: bool = False) -> dict[str, Any]:
    """`position` writes `deterministic: false` on the faker rule. The output comparison leaves
    it omitted, so E3 checks the default; the config-hash baseline pins the position mode."""
    (tmp_path / "p.csv").write_text("id,n,c,s\n1,a,x,u\n2,b,y,v\n3,a,z,w\n", encoding="utf-8")
    return {
        "version": 2,
        "global_settings": dict(seed),
        "sources": {
            "people": {
                "type": "file",
                "format": "csv",
                "has_header": True,
                "path": str(tmp_path / "p.csv"),
            }
        },
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {
                        "name": "n",
                        "strategy": "faker",
                        "provider": "person_first_name",
                        **({"deterministic": False} if position else {}),
                    },
                    {
                        "name": "c",
                        "strategy": "categorical",
                        "namespace": "c_ns",
                        "provider_config": {"categories": ["a", "b", "c"]},
                    },
                    {
                        "name": "s",
                        "strategy": "shuffle",
                        "namespace": "s_ns",
                        "deterministic": True,
                    },
                ],
            }
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
    }


def _run_mask(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    table = pa.table(
        {
            "id": ["1", "2", "3"],
            "n": ["a", "b", "a"],
            "c": ["x", "y", "z"],
            "s": ["u", "v", "w"],
        }
    )
    dump = PipelineConfig.model_validate(cfg).model_dump()
    result = run_pipeline(
        dump,
        sources={"people": table},
        engine_version="key-one-e1",
        key_provider=THROWAWAY_KEY_PROVIDER,
    )
    return result.outputs["people"].to_pylist()


def test_seed_is_optional() -> None:
    dump = PipelineConfig.model_validate(_generate_config({})).model_dump()
    assert dump["global_settings"]["seed"] is None
    plan = compile_plan(
        _generate_config({}), empty_profile(), decoy_engine_version="test", sources=NO_SOURCES
    )
    assert DEFAULT_SEED == 0
    assert plan.seed_envelope.job_seed == DEFAULT_SEED.to_bytes(8, "big") == bytes(8)


def test_omitted_seed_equals_seed_zero(tmp_path: Path) -> None:
    assert _run_mask(_mask_config({}, tmp_path)) == _run_mask(_mask_config({"seed": 0}, tmp_path))


def test_generate_with_no_seed() -> None:
    omitted = compile_and_generate(_generate_config({}))
    zero = compile_and_generate(_generate_config({"seed": 0}))
    assert omitted["customers"].equals(zero["customers"])


def _profile_cfg(path: Path, seed: dict[str, Any]) -> dict[str, Any]:
    return declare_rest(
        {
            "global_settings": dict(seed),
            "sources": {
                "t": {"type": "file", "format": "csv", "path": str(path), "has_header": True}
            },
            "relationships": [],
        }
    )


def test_profile_with_no_seed_equals_seed_zero(tmp_path: Path) -> None:
    path = tmp_path / "big.csv"
    path.write_text(
        "id,v\n" + "\n".join(f"{i},{i * 7 % 13}" for i in range(500)) + "\n", encoding="utf-8"
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        omitted = profile_source(_profile_cfg(path, {}), sample_rows=50, residency="full")
        zero = profile_source(_profile_cfg(path, {"seed": 0}), sample_rows=50, residency="full")

    def fields(p: Any) -> dict[str, Any]:
        d = dataclasses.asdict(p)
        d.pop("profiled_at")
        return copy.deepcopy(d)

    assert fields(omitted) == fields(zero)
    assert omitted.profile_seed == zero.profile_seed == DEFAULT_SEED


def test_omitted_seed_hashes_as_seed_zero(tmp_path: Path) -> None:
    from decoy_engine import pipeline_config_hash

    def h(seed: dict[str, Any]) -> str:
        dump = PipelineConfig.model_validate(
            _mask_config(seed, tmp_path, position=True)
        ).model_dump()
        return pipeline_config_hash(dump)

    assert h({}) == h({"seed": 0}) == h({"seed": None})
    assert h({"seed": 7}) != h({"seed": 0})
    # The explicit-seed hash is the one main computes (recorded on 696a0b5c).
    assert h({"seed": 7}) == "9c7cb42d081625db38bcfc7387e64131793f49daf9a5cd0d70ac138c6ba22c4e"
