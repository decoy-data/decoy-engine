"""The hero dataset and the shared constants of the proof manifest generator.

Split out of `gen_proof_manifest.py`, which only the per-capability proofs and the build stay in.
"""

from __future__ import annotations

import tempfile
import tomllib
from pathlib import Path

import pandas as pd
import pyarrow as pa

from decoy_engine.config._pipeline import PipelineConfig
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.keyprovider import SecretKeyProvider

SAMPLE_ROWS = 5
_CSV_IN = {"type": "file", "format": "csv", "has_header": True}
_INT_TEXT = {"logical_type": "integer", "parse_format": {"id": "integer/ascii/v1"}}

_PYPROJECT_PATH = Path(__file__).resolve().parents[2] / "pyproject.toml"


def _released_engine_version() -> str:
    # pyproject `[project].version` is the engine's one version source
    # (tests/unit/test_version_agreement.py holds the module, lock and CHANGELOG to it).
    with _PYPROJECT_PATH.open("rb") as fh:
        return str(tomllib.load(fh)["project"]["version"])


ENGINE_VERSION = _released_engine_version()

_PROOF_SECRET = b"decoy-proof-manifest-throwaway-secret!"
_PROOF_KEY = SecretKeyProvider(_PROOF_SECRET)


def _records(df: pd.DataFrame, n: int = SAMPLE_ROWS) -> list[dict]:
    # JSON-safe: cast every cell to str so the marketing site renders verbatim
    # and the sentry diff is stable across pandas dtype quirks.
    return [
        {col: ("" if pd.isna(v) else str(v)) for col, v in row.items()}
        for row in df.head(n).to_dict(orient="records")
    ]


def _hero() -> dict:
    # Source frames: the runnable_demo healthcare warehouse, trimmed to
    # SAMPLE_ROWS rows. members is the FK parent; claims is the child.
    members = pd.DataFrame(
        {
            "member_id": [f"{100000000 + i}" for i in range(SAMPLE_ROWS)],
            "ssn": [f"{500 + i:03d}-{10 + i:02d}-{1000 + i:04d}" for i in range(SAMPLE_ROWS)],
            "first_name": ["Ava", "Ben", "Cara", "Dan", "Eve"][:SAMPLE_ROWS],
            "last_name": ["Reed", "Shaw", "Tran", "Underwood", "Vance"][:SAMPLE_ROWS],
            "email": [f"user{i}@example.com" for i in range(SAMPLE_ROWS)],
            "city": ["Austin"] * SAMPLE_ROWS,
            "state": ["TX"] * SAMPLE_ROWS,
            "zip": [f"{73301 + i}" for i in range(SAMPLE_ROWS)],
        }
    )
    claims = pd.DataFrame(
        {
            "member_id": [f"{100000000 + (i % SAMPLE_ROWS)}" for i in range(SAMPLE_ROWS)],
            "claim_id": [f"{700000 + i}" for i in range(SAMPLE_ROWS)],
            "billed_amount": [round(100.0 + 13.5 * i, 2) for i in range(SAMPLE_ROWS)],
        }
    )
    providers = pd.DataFrame(
        {
            "npi": [f"{1000000000 + i}" for i in range(SAMPLE_ROWS)],
            "pan": [f"4{i:015d}" for i in range(SAMPLE_ROWS)],
        }
    )

    # profile_source reads the sources config block from disk to build column
    # profiles and FK structure. Write temp CSVs so the profiler gets real data;
    # run_pipeline then uses the caller-supplied Arrow tables for masking.
    with tempfile.TemporaryDirectory() as _tmp:
        tmp = Path(_tmp)
        members.to_csv(tmp / "members.csv", index=False)
        claims.to_csv(tmp / "claims.csv", index=False)
        providers.to_csv(tmp / "providers.csv", index=False)
        return _run_hero(members, claims, providers, tmp)


def _run_hero(
    members: pd.DataFrame,
    claims: pd.DataFrame,
    providers: pd.DataFrame,
    tmp: Path,
) -> dict:
    config = {
        "version": 2,
        "global_settings": {"seed": 1234567, "post_validation": False},
        # PipelineConfig requires sources and targets; profile_source reads the temp CSVs for
        # real column types and FK structure, then the engine ignores these paths and uses
        # the caller-supplied Arrow tables instead.
        "sources": {
            "members": {**_CSV_IN, "path": str(tmp / "members.csv")},
            "claims": {**_CSV_IN, "path": str(tmp / "claims.csv")},
            "providers": {**_CSV_IN, "path": str(tmp / "providers.csv")},
        },
        "targets": {
            "members": {"type": "file", "format": "csv", "path": "/dev/null.members"},
            "claims": {"type": "file", "format": "csv", "path": "/dev/null.claims"},
            "providers": {"type": "file", "format": "csv", "path": "/dev/null.providers"},
            "audit_log": {"type": "file", "format": "csv", "path": "/dev/null.audit_log"},
        },
        "namespaces": {"member_identity": {"declared_by": ["members.member_id"]}},
        "tables": [
            {
                "name": "members",
                "columns": [
                    {
                        "name": "member_id",
                        "strategy": "fpe",
                        "namespace": "member_identity",
                        "provider_config": {"charset": "digits", "preserve_separators": True},
                    },
                    {
                        "name": "ssn",
                        "strategy": "fpe",
                        "namespace": "ssn_space",
                        "provider_config": {"charset": "digits", "preserve_separators": True},
                    },
                    {
                        "name": "first_name",
                        "strategy": "faker",
                        "provider": "composite_name_email",
                        "coherent_with": ["last_name", "email"],
                        "namespace": "member_pii",
                    },
                    {
                        "name": "last_name",
                        "strategy": "faker",
                        "provider": "composite_name_email",
                        "coherent_with": ["first_name", "email"],
                        "namespace": "member_pii",
                    },
                    {
                        "name": "email",
                        "strategy": "faker",
                        "provider": "composite_name_email",
                        "coherent_with": ["first_name", "last_name"],
                        "namespace": "member_pii",
                    },
                    {
                        "name": "city",
                        "dtype": "string",
                        "strategy": "faker",
                        "provider": "composite_city_state_zip",
                        "coherent_with": ["zip"],
                        "provider_config": {"keep": ["state"]},
                    },
                    {"name": "state", "dtype": "string", "strategy": "passthrough"},
                    {
                        "name": "zip",
                        "dtype": "string",
                        "strategy": "faker",
                        "provider": "composite_city_state_zip",
                        "coherent_with": ["city"],
                        "provider_config": {"keep": ["state"]},
                    },
                ],
            },
            {
                "name": "claims",
                "columns": [
                    {"name": "member_id", "strategy": "from_parent"},
                    {
                        "name": "claim_id",
                        "strategy": "fpe",
                        "namespace": "claim_space",
                        "provider_config": {"charset": "digits"},
                    },
                    {"name": "billed_amount", "strategy": "passthrough"},
                ],
            },
            {
                "name": "providers",
                "columns": [
                    {
                        "name": "npi",
                        "strategy": "fpe",
                        "namespace": "npi_space",
                        "provider_config": {"charset": "digits"},
                    },
                    {
                        "name": "pan",
                        "strategy": "fpe",
                        "namespace": "pan_space",
                        "provider_config": {"charset": "digits", "validate_luhn": True},
                    },
                ],
            },
            {
                "name": "audit_log",
                "row_count": SAMPLE_ROWS,
                "generate_columns": [
                    {"name": "event_id", "type": "sequence", "start": 1, "step": 1},
                    {"name": "actor", "type": "faker", "faker_type": "user_name"},
                    {
                        "name": "action",
                        "type": "categorical",
                        "categories": ["view", "edit", "export", "delete"],
                    },
                ],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "members", "columns": ["member_id"]},
                "children": [{"table": "claims", "columns": ["member_id"]}],
                "orphan_policy": "fail",
            }
        ],
    }

    cfg = PipelineConfig.model_validate(config).model_dump()
    sources = {
        "members": pa.Table.from_pandas(members),
        "claims": pa.Table.from_pandas(claims),
        "providers": pa.Table.from_pandas(providers),
    }
    # Keyed strategies need a secret in every release phase; a fixed throwaway keeps the manifest
    # reproducible (it documents behavior, not secrecy).
    result = run_pipeline(cfg, sources, engine_version=ENGINE_VERSION, key_provider=_PROOF_KEY)
    out = result.outputs

    inputs = {"members": members, "claims": claims, "providers": providers}
    tables = [
        {"name": name, "input": _records(inputs[name]), "output": _records(out[name].to_pandas())}
        for name in ("members", "claims", "providers")
    ]
    return {
        "name": "HIPAA claims warehouse",
        "disguise": "hipaa",
        "tables": tables,
        "audit_log": _records(out["audit_log"].to_pandas()),
        "invariants": [
            "Foreign keys stay valid: every masked claims.member_id still joins to a masked members row.",
            "Reversible identifiers use format-preserving encryption: shape and length are preserved.",
            "Name and email are replaced as a unit. The state stays, and city and zip are replaced with a real city and zip of the same state.",
            "The audit_log table is generated from scratch and contains no source data.",
        ],
    }
