"""One vaulted column per strategy, with the data of two runs, `a` and `b`."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine import unmask_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.unmask import UnmaskResult
from decoy_engine.vault import collect_vault_entries, vault_writer_for_config
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_purposes._cases import Vault
from tests.acceptance.key_purposes._run import build_config

Data = dict[str, list[Any]]


@dataclass(frozen=True)
class VaultCase:
    """`column` is the vaulted entry; `helpers` are passthrough columns it reads."""

    column: dict[str, Any]
    a: Data
    b: Data
    helpers: tuple[str, ...] = ()
    token_vault: bool = False

    @property
    def name(self) -> str:
        return str(self.column["name"])

    @property
    def is_full_hash(self) -> bool:
        return self.column["strategy"] == "hash" and not self.column.get("provider_config")


def _v(strategy: str, **more: Any) -> dict[str, Any]:
    return {"name": "v", "strategy": strategy, "namespace": "ns", "vault": True} | more


def _plain(a: list[Any], b: list[Any], strategy: str, **more: Any) -> VaultCase:
    return VaultCase(_v(strategy, **more), {"v": a}, {"v": b})


def _reading(strategy: str, options: dict[str, Any], a: list[Any], b: list[Any], **helpers: Any):
    """A case whose rule reads other columns, the same in both runs."""
    return VaultCase(
        _v(strategy, provider_config=options),
        {"v": a, **helpers},
        {"v": b, **helpers},
        helpers=tuple(helpers),
    )


NAMES_A = ["alice", "bob", "carol", "alice", "dave", "erin", "frank", "gina"]
NAMES_B = ["heidi", "ivan", "judy", "heidi", "mallory", "niaj", "olivia", "peggy"]
DATES_A = [f"2020-{m:02d}-1{d}" for m in (1, 2, 3, 4) for d in (0, 5)]
DATES_B = [f"2021-{m:02d}-2{d}" for m in (5, 6, 7, 8) for d in (0, 5)]
CODES_A = ["A000", "E119", "I10", "J449", "K219", "M545", "N390", "R51"]
CODES_B = ["B200", "C509", "D649", "F329", "G430", "H269", "L409", "S610"]
NOTES_A = ["mail ann@example.com now", "mail bo@example.com now", "call 555-010-0001"]
NOTES_B = ["mail cy@example.org now", "mail di@example.org now", "call 555-019-0002"]
NUMS_A = [3, 17, 25, 33, 41, 58, 66, 79]
NUMS_B = [4, 19, 27, 36, 44, 52, 68, 71]
DATE = {"date_format": "%Y-%m-%d"}

CASES: dict[str, VaultCase] = {
    "hash": _plain(NAMES_A, NAMES_B, "hash"),
    "redact": _plain(["alice"], ["bob"], "redact"),
    "truncate": _plain(
        ["abc-alice", "abd-bob"],
        ["abc-heidi", "abd-ivan"],
        "truncate",
        provider_config={"length": 3},
    ),
    "tokenize": VaultCase(_v("tokenize"), {"v": NAMES_A}, {"v": NAMES_B}, token_vault=True),
    "faker": _plain(NAMES_A, NAMES_B, "faker", provider="person_first_name", deterministic=True),
    "categorical": _plain(
        NAMES_A, NAMES_B, "categorical", provider_config={"categories": ["x", "y"]}
    ),
    "code_set": _plain(CODES_A, CODES_B, "code_set", provider_config={"code_set": "icd10"}),
    "bucketize": _plain(NUMS_A, NUMS_B, "bucketize", provider_config={"width": 10}),
    "top_code": _plain(
        NUMS_A, NUMS_B, "top_code", provider_config={"cap": 30, "over_label": "30+"}
    ),
    "shuffle": _plain(NAMES_A, NAMES_B, "shuffle"),
    "date_shift": _plain(
        DATES_A, DATES_B, "date_shift", provider_config={"min_days": -30, "max_days": 30, **DATE}
    ),
    "bucket_perturb": _plain(
        DATES_A, DATES_B, "bucket_perturb", provider_config={"bucket": "month", **DATE}
    ),
    "formula": _plain(NAMES_A, NAMES_B, "formula", provider_config={"formula": "randint(1, 1000)"}),
    "text_redact": _plain(NOTES_A, NOTES_B, "text_redact"),
    "text_mask": _plain(NOTES_A, NOTES_B, "text_mask"),
    "nested": _plain(
        [f'{{"a":"{n}"}}' for n in NAMES_A[:3]],
        [f'{{"a":"{n}"}}' for n in NAMES_B[:3]],
        "nested",
        provider_config={"target": "$.a", "strategy": "redact"},
    ),
    "geo_generalize": _plain(
        ["78701", "78702", "02108"],
        ["60601", "60602", "94110"],
        "geo_generalize",
        provider_config={"type": "zip", "cascade": ["zip3", "suppress"]},
    ),
    "group_key": _reading(
        "group_key", {"group_by": "g"}, NAMES_A[:4], NAMES_B[:4], g=["1", "2", "1", "3"]
    ),
    # A joint_mask column carries the name its reference table gives it.
    "joint_mask": VaultCase(
        _v(
            "joint_mask",
            name="zip",
            provider_config={"columns": ["zip"], "reference": "us_zip5_city_state", "key_by": "id"},
        ),
        {"zip": ["78701", "02108", "60601"], "id": ["p1", "p2", "p3"]},
        {"zip": ["94110", "10001", "73301"], "id": ["p1", "p2", "p3"]},
        helpers=("id",),
    ),
    "derived": _reading("derived", {"expression": "n + 1"}, NAMES_A[:3], NAMES_B[:3], n=[1, 2, 3]),
    "derived_aggregate": _reading(
        "derived_aggregate", {"column": "n", "op": "sum"}, NAMES_A[:1], NAMES_B[:1], n=[5]
    ),
    "grouped_series": _reading(
        "grouped_series",
        {"group_by": "g", "order_by": "o"},
        [1, 2, 3, 4],
        [10, 20, 30, 40],
        g=["a", "a", "b", "b"],
        o=[1, 2, 1, 2],
    ),
    "windowed_date": _reading(
        "windowed_date",
        {"anchor": "s", "min_days": 1, "max_days": 30},
        DATES_A,
        DATES_B,
        s=["2020-01-01"] * 8,
    ),
}


@dataclass(frozen=True)
class Run:
    config: dict[str, Any]
    source: dict[str, pa.Table]
    masked: dict[str, pa.Table]
    vault: str


def mask(
    folder: Path,
    tables: dict[str, tuple[Data, list[dict[str, Any]]]],
    *,
    token_vault: bool = False,
    run_kwargs: dict[str, Any] | None = None,
    **extra: Any,
) -> Run:
    """Run the mask pipeline over `tables` and write its vault."""
    folder.mkdir(parents=True, exist_ok=True)
    built = {name: (pa.table(data), columns) for name, (data, columns) in tables.items()}
    config = PipelineConfig.model_validate(build_config(folder, built, **extra)).model_dump()
    sources = {name: table for name, (table, _) in built.items()}
    writer = vault_writer_for_config(config, key_provider=THROWAWAY_KEY_PROVIDER)
    result = run_pipeline(
        config,
        sources=sources,
        engine_version="vault-origin",
        key_provider=THROWAWAY_KEY_PROVIDER,
        vault_writer=writer,
        **(run_kwargs or {}),
        **({"token_vault_writer": Vault()} if token_vault else {}),
    )
    path = str(folder / "v.bin")
    writer.write(path)
    return Run(config, sources, dict(result.outputs), path)


def mask_case(folder: Path, case: VaultCase, data: Data) -> Run:
    columns = [case.column, *({"name": n, "strategy": "passthrough"} for n in case.helpers)]
    return mask(folder, {"t": (data, columns)}, token_vault=case.token_vault)


def unmask(run: Run, vault_path: str | None = None, **kwargs: Any) -> UnmaskResult:
    return unmask_pipeline(
        run.config,
        run.masked,
        vault_path=run.vault if vault_path is None else vault_path,
        key_provider=THROWAWAY_KEY_PROVIDER,
        **kwargs,
    )


def cells(table: pa.Table, column: str) -> list[str | None]:
    return [None if v is None else str(v) for v in table[column].to_pylist()]


def recorded(run: Run) -> dict[tuple[str, str], set[str | None]]:
    """Every source each `(namespace, masked)` key stood for in the run, None for no original."""
    found: dict[tuple[str, str], set[str | None]] = {}
    for namespace, masked, source in collect_vault_entries(run.config, run.source, run.masked):
        found.setdefault((namespace, masked), set()).add(source)
    return found
