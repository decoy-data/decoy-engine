"""T8: a config without `letter_case` gives the output, plan and pool identity it gave before it.

The literals were captured at commit a10f230c, which has no such option.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.generation.pool import PoolBuilder
from decoy_engine.plan import compile_plan, plan_to_yaml
from decoy_engine.profile import profile_source
from decoy_engine.providers_v2 import get_default_registry
from tests.acceptance.output_case import _job

_COLUMNS = [
    _job.faker("first", "person_first_name", pool_size=200),
    _job.faker("last", "person_last_name", pool_size=200, cardinality_mode="unique"),
    _job.faker("email", "person_email", provider_config={"domain": "safe"}, pool_size=200),
    {
        "name": "doc",
        "strategy": "nested",
        "provider": "address_city",
        "provider_config": {"target": "$.city", "strategy": "faker"},
        "namespace": "doc",
    },
]

_WANT = {
    "output": "2a9e060696a99c865dcfec959fd4371a9f0c2f42cc053cb981b3a7fbd29123d8",
    "plan": "f8b5051872bed5980785aad9a2a6b7f055bb51f8851465f169fa13dbb37e44a5",
    "checks_passed": "9fd54cf875b74b099dc789afb0363a0248207e5afeac69491c200ed83066bef5",
    "warnings": [],
    "identity": [
        "26ba5ee7206cee8c9f02281ece0a6278c57951db0d04c07f28484d1c8707b748",
        "cf118b652710b74d",
    ],
}


def _facts(tmp_path: Path) -> dict[str, Any]:
    cfg = _job.config(tmp_path, {"t": _COLUMNS})
    names = ["Ann", "Bob", None, "O'Neill", "SMITH", "lee", "Kim Park", "Ito"]
    data = pa.table(
        {
            "first": names,
            "last": names,
            "email": [None if n is None else f"{n}@example.com" for n in names],
            "doc": [json.dumps({"city": n}) for n in names],
        }
    )
    result = _job.run(cfg, {"t": data})
    out = _job.outputs(cfg, result, "t").to_pylist()
    plan = compile_plan(cfg, profile_source(cfg), decoy_engine_version="x", sources=NO_SOURCES)
    # The sources live under a temporary directory, so the two hashes over their paths and file
    # times are left out of the plan text; the config hash is taken without the paths.
    text = "\n".join(
        line
        for line in plan_to_yaml(plan).splitlines()
        if not line.startswith(("pipeline_config_hash:", "profile_hash:"))
    )
    identity = PoolBuilder(get_default_registry()).identity_for(
        "person_email",
        size=200,
        job_seed=b"\x07" * 8,
        config={"domain": "safe"},
        namespace="n",
    )
    return {
        "output": hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest(),
        "plan": hashlib.sha256(text.encode()).hexdigest(),
        "checks_passed": hashlib.sha256(
            "\n".join(plan.plan_compile.checks_passed).encode()
        ).hexdigest(),
        "warnings": [w.code for w in result.warnings],
        "identity": [identity[2].split("|")[0], identity[3].hex()],
    }


def test_a_config_without_the_option_is_unchanged(tmp_path: Path) -> None:
    assert _facts(tmp_path) == _WANT
