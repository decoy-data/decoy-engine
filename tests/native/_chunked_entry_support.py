"""Shared builders for the `run_mask_chunked` production-contract tests.

Kept out of the test modules so the three contract files (values/schema,
side channels, evidence/errors) share one config shape, one key, and one way
of running the oracle and the new entry point on the same chunks.
"""

from __future__ import annotations

import contextlib
import importlib.util
from collections.abc import Iterable, Iterator
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.config._pipeline import PipelineConfig
from decoy_engine.execution._chunked_carry import CarryPlan
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.keyprovider import SecretKeyProvider
from tests._refusal_text import Outcome, args_of_outcome, assert_summary_only, record_outcomes

COMPANION_PRESENT = importlib.util.find_spec("decoy_engine_native") is not None
NEEDS_COMPANION = pytest.mark.skipif(
    not COMPANION_PRESENT,
    reason="decoy-engine-native companion not installed; the companion-present CI job covers this",
)

ENGINE_VERSION = "b1-contract"
MASK_KEY = bytes(range(32))
TABLE = "t"


def key_provider(secret: bytes = MASK_KEY) -> SecretKeyProvider:
    return SecretKeyProvider(secret=secret, key_version="v1")


def vault_key() -> bytes:
    """The key a `VaultWriter` needs to match the run's resolved mask key."""
    return key_provider().mask_key()


def make_config(
    columns: list[dict[str, Any]],
    *,
    extra_tables: list[dict[str, Any]] | None = None,
    relationships: list[dict[str, Any]] | None = None,
    global_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    # `when` is rejected by ColumnConfig validation but read by the engine from the
    # dumped dict, so pull it out before validating and put it back afterwards.
    whens = {c["name"]: c["when"] for c in columns if "when" in c}
    columns = [{k: v for k, v in c.items() if k != "when"} for c in columns]
    tables = [{"name": TABLE, "columns": columns}, *(extra_tables or [])]
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 20261001, "post_validation": False, **(global_settings or {})},
        "sources": {
            t["name"]: {"type": "file", "format": "csv", "has_header": True, "path": "/dev/null"}
            for t in tables
        },
        "targets": {
            t["name"]: {"type": "file", "format": "csv", "path": f"/dev/null.{t['name']}"}
            for t in tables
        },
        "tables": tables,
    }
    if relationships is not None:
        raw["relationships"] = relationships
    dumped = PipelineConfig.model_validate(raw).model_dump()
    for col in dumped["tables"][0]["columns"]:
        if col["name"] in whens:
            col["when"] = whens[col["name"]]
    return dumped


def redact(name: str, **cfg: Any) -> dict[str, Any]:
    col: dict[str, Any] = {"name": name, "strategy": "redact"}
    if cfg:
        col["provider_config"] = cfg
    return col


def truncate(name: str, length: int = 3) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "truncate",
        "provider_config": {"length": length, "keep": "head"},
    }


def passthrough(name: str) -> dict[str, Any]:
    return {"name": name, "strategy": "passthrough"}


def hash_col(name: str, namespace: str | None = None) -> dict[str, Any]:
    return {"name": name, "strategy": "hash", "namespace": namespace or f"ns_{name}"}


def categorical(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "categorical",
        "namespace": f"ns_{name}",
        "deterministic": True,
        "provider_config": {"categories": ["a", "b", "c"]},
    }


FORCE_ORACLE_VALUE = "2020-03-15"


def force_oracle(name: str) -> dict[str, Any]:
    """A column that is never native-admissible, so a table that carries it runs on the
    oracle route. It is a deterministic categorical with NUMERIC categories: the native
    categorical domain is all-string categories, so the dispatcher declines it with
    `fallback_policy_not_native:<name>:python_only`. `deterministic` and the namespace are
    both required: without them the config is rejected before routing. Callers assert
    `native_admitted is False` plus that exact column-qualified reason, so a forced leg
    cannot silently become a native run. Its source column holds `FORCE_ORACLE_VALUE`."""
    return {
        "name": name,
        "strategy": "categorical",
        "deterministic": True,
        "namespace": f"force_oracle/{name}",
        "provider_config": {"categories": [1, 2, 3]},
    }


def is_forced(col: dict[str, Any]) -> bool:
    """True for a column built by `force_oracle`."""
    return str(col.get("namespace", "")).startswith("force_oracle/")


def forced_reason(name: str) -> str:
    """The exact reason the dispatcher gives for a `force_oracle(name)` column."""
    return f"fallback_policy_not_native:{name}:python_only"


def faker_col(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "faker",
        "provider": "person_first_name",
        "deterministic": True,
        "namespace": f"ns_{name}",
        "pool_size": 40,
    }


def split(table: pa.Table, size: int) -> list[pa.Table]:
    """Uneven tail on purpose: callers pick a size that does not divide the rows."""
    return [table.slice(i, size) for i in range(0, table.num_rows, size)]


def column_values(chunks: Iterable[pa.Table], name: str) -> list[Any]:
    return [v for chunk in chunks for v in chunk.column(name).to_pylist()]


def string_source(n: int = 11) -> pa.Table:
    return pa.table(
        {
            "s": pa.array(
                [None if i % 5 == 2 else f"value-{i:04d}" for i in range(n)], pa.string()
            ),
            "p": pa.array([None if i % 4 == 1 else i for i in range(n)], pa.int64()),
        }
    )


def _core_without_sources() -> Any:
    import inspect

    from decoy_engine.execution.native.chunked._core import mask_chunked

    sig = inspect.signature(mask_chunked)
    return sig.replace(parameters=[p for p in sig.parameters.values() if p.name != "sources"])


def mask_chunked_in_job(*args: Any, **kwargs: Any) -> Any:
    """The core `mask_chunked` (it takes a vault writer, which the public entry refuses) for a
    single table: the job's other tables are `NO_SOURCES`. Its signature is the core's without
    `sources`, so a caller that binds arguments against it sees the public entry's shape."""
    from decoy_engine.contracts.column_shape import NO_SOURCES
    from decoy_engine.execution.native.chunked._core import mask_chunked

    return mask_chunked(*args, sources=NO_SOURCES, **kwargs)


mask_chunked_in_job.__signature__ = _core_without_sources()  # type: ignore[attr-defined]


def force_whole_oracle(monkeypatch: Any) -> None:
    """Reference mode for evidence tests that need the whole table on the oracle.

    A table with a Python-only column beside native columns now runs mixed. A test whose subject
    is the whole-oracle route's evidence says so here instead of using one Python-only column to
    force it, and the mixed route has its own assertions."""
    from decoy_engine.execution.native import _chunked_entry

    monkeypatch.setattr(_chunked_entry, "try_mixed", lambda preflight, *_a, **_k: (preflight, None))


@contextlib.contextmanager
def poisoned_chunked_oracle() -> Iterator[None]:
    """Fail the test if the chunked oracle leg runs: the table must stay native."""
    from decoy_engine.execution.native import _chunked_entry

    def boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("the chunked oracle leg ran on a table that must stay native")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_chunked_entry, "_oracle_route", boom)
        yield


def record_carry_diagnosis(monkeypatch: pytest.MonkeyPatch) -> list[Outcome]:
    """Each `CarryPlan._raise_if_read` call with the exception it raised. That method is the one
    place that names the table, the column and the chunk of a read passthrough refusal."""
    return record_outcomes(monkeypatch, CarryPlan, "_raise_if_read")


def assert_carry_diagnosis(
    diagnosed: list[Outcome], exc: BaseException, column: str, chunk_index: int
) -> None:
    """``exc`` is the coded read passthrough refusal that `_raise_if_read` raised for ``TABLE``,
    ``column`` and ``chunk_index``, chained to the conversion error that caused it."""
    assert isinstance(exc, ExecutionError), repr(exc)
    assert_summary_only(exc, reasons.runtime.CHUNKED_PASSTHROUGH_VALUE_UNREPRESENTABLE)
    assert exc.column == column
    assert exc.__cause__ is not None
    site = args_of_outcome(diagnosed, exc)
    assert (site["table"], site["name"], site["chunk_index"]) == (TABLE, column, chunk_index)
