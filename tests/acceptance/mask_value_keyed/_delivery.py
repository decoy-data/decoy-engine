"""MASK-VALUE-KEYED: the one delivery choke point of the acceptance package.

`attempt_case` is the only function here that calls `run_pipeline` or reads output (the package
guard in `test_delivery_guard.py` fails on any other module that does). It returns one of two
checked results: `Delivered`, or `Refused` for a declared product error whose text was scanned
for source values. Its one `try` wraps config validation and the pipeline run only and catches
only `PRODUCT_REFUSALS`; output reading and every check run after it. On a delivery it checks,
before it returns rows, that

- every source row came back once, with a null where the source was null;
- Rule A: no delivered value is a source value of the whole job, by typed value or by text;
- Rule B: every delivered value satisfies `case.allowed` for its target;
- with `post_validation`, the product validation passed and, for an ungated scalar `unique` or
  `match` case, evaluated a distinct count for the column.

Tests apply their strict `xfail` only after `attempt_case` returns, so a delivery defect is never
hidden by an expected failure.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pydantic

from decoy_engine.config import PipelineConfig
from decoy_engine.errors import DecoyError
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile._readers import LazySource
from tests import _route_ledger
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.mask_value_keyed._cases import Case, Target, cleartext_forms
from tests.acceptance.mask_value_keyed._routes import ROUTE_TABLE

ROUTES: dict[str, dict[str, Any]] = {name: spec.run_kwargs for name, spec in ROUTE_TABLE.items()}

TABLE = "t"
_NESTED_KEEP = "KEEP"


class DeliveryError(AssertionError):
    """A delivered row broke Rule A, Rule B or a shape check. Names the row and target only."""


# Every refusal a test expects derives from DecoyError (MaskSecretError, GenerationError,
# PlanCompileError, RowErrorsFailedError, ConfigError). A builtin is never added here: a product
# refusal raised as a bare ValueError is a product finding.
PRODUCT_REFUSALS: tuple[type[Exception], ...] = (DecoyError, pydantic.ValidationError)


@dataclass(frozen=True)
class Refused:
    """A declared product refusal. Built only by `_refused`, after the text scan."""

    exc: Exception

    @property
    def code(self) -> str | None:
        if isinstance(self.exc, pydantic.ValidationError):
            # A config refusal is a validation error whose line type is the reason code.
            return str(self.exc.errors()[0]["type"])
        return getattr(self.exc, "code", None)


def refusal_code(outcome: Delivered | Refused) -> str | None:
    return outcome.code if isinstance(outcome, Refused) else None


def _texts(exc: BaseException | None) -> list[str]:
    out: list[str] = []
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        out += [str(exc), repr(exc)]
        exc = exc.__cause__ or exc.__context__
    return out


def _refused(exc: Exception, case: Case, source: pa.Table) -> Refused:
    text = "\n".join(_texts(exc))
    for form in job_cleartext([(source, t) for t in case.targets], canaries_only=True):
        if str(form) in text:
            raise DeliveryError("refusal text carries a source value") from exc
    return Refused(exc)


@dataclass(frozen=True)
class Peer:
    """A second masked table of one job (AT-16h): its mask columns after `rid`, source and targets."""

    name: str
    columns: list[dict[str, Any]]
    table: pa.Table
    targets: tuple[Target, ...]


@dataclass
class Delivered:
    case: Case
    keys: list[Any]
    rows: dict[str, dict[str, Any]]  # rid -> target label -> value (a list for a nested leaf)
    result: Any = None
    records: list[dict[str, Any]] = field(default_factory=list)
    peer_rows: dict[str, dict[str, Any]] = field(default_factory=dict)  # the peer table's rows

    def values(self, target: Target | None = None) -> list[Any]:
        """One delivered value per row in source order; a nested leaf gives its first match."""
        target = target or self.case.targets[0]
        out = []
        for i in range(len(self.keys)):
            cell = self.rows[f"r{i:03d}"][target.label]
            out.append(cell[0] if target.leaf is not None and cell is not None else cell)
        return out

    def document(self, target: Target, row: int = 0) -> Any:
        """The delivered JSON document of a nested column, parsed, for a whole-frame run."""
        return json.loads(self.result.outputs[TABLE].to_pylist()[row][target.column])

    def by_key(self, target: Target | None = None) -> dict[Any, Any]:
        """key -> delivered value; the same key must always map to one value."""
        mapping: dict[Any, Any] = {}
        for key, value in zip(self.keys, self.values(target), strict=True):
            if key is None:
                continue
            if key in mapping and mapping[key] != value:
                raise DeliveryError(f"key {key!r} delivered two values")
            mapping[key] = value
        return mapping


def _raw_config(
    case: Case,
    tmp: Path,
    table: pa.Table,
    *,
    seed: int | None,
    name: str,
    mutate: Callable[[list[dict[str, Any]]], None] | None,
    with_fk: bool = False,
    peer: Peer | None = None,
    extra_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    columns = [{"name": "rid", "strategy": "passthrough"}, *case.build(tmp)]
    if mutate is not None:
        mutate(columns)
    if with_fk:
        columns.append({"name": "fk", "strategy": "hash", "namespace": "fk_ns"})
    raw = {
        "version": 2,
        "global_settings": {} if seed is None else {"seed": seed},
        "sources": {name: {"type": "file", "format": "parquet", "path": str(tmp / "t.parquet")}},
        "tables": [{"name": name, "columns": columns}],
        "targets": {
            name: {"type": "file", "format": "parquet", "path": str(tmp / "t.out.parquet")}
        },
    }
    pq.write_table(table, tmp / "t.parquet")
    if peer is not None:
        pq.write_table(peer.table, tmp / f"{peer.name}.parquet")
        raw["sources"][peer.name] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp / f"{peer.name}.parquet"),
        }
        raw["targets"][peer.name] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp / f"{peer.name}.out.parquet"),
        }
        raw["tables"].append(
            {
                "name": peer.name,
                "columns": [{"name": "rid", "strategy": "passthrough"}, *peer.columns],
            }
        )
    raw.update(extra_config or {})
    if with_fk:
        # The sequential and out-of-core routes run only a job with a relationship (a string key on
        # both ends, the pair the out-of-core route admits). `dim` is that parent; the masked column under test is unrelated to it.
        pq.write_table(pa.table({"k": pa.array(["1", "2", "3", "4"])}), tmp / "dim.parquet")
        raw["sources"]["dim"] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp / "dim.parquet"),
        }
        raw["targets"]["dim"] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp / "dim.out.parquet"),
        }
        raw["tables"].append(
            {"name": "dim", "columns": [{"name": "k", "strategy": "hash", "namespace": "fk_ns"}]}
        )
        raw["relationships"] = [
            {
                "parent": {"table": "dim", "columns": ["k"]},
                "children": [{"table": name, "columns": ["fk"]}],
                "orphan_policy": "preserve",
                "namespace": "fk_ns",
            }
        ]
    return raw


def job_cleartext(
    masked: Sequence[tuple[pa.Table, Target]], *, canaries_only: bool = False
) -> set[Any]:
    """Every non-null source cell of every masked target of the job, typed and as text.

    `masked` pairs each source table with one masked target in it, across all the job's tables,
    so a key that a parent table publishes unchanged is a leak here too. Nested leaves count.
    With `canaries_only` a bool cell is skipped: it has no canary form ("True" and "1" occur in
    ordinary messages).
    """
    found: set[Any] = set()
    for table, target in masked:
        for cell in table.column(target.column).to_pylist():
            if cell is None or (canaries_only and isinstance(cell, bool)):
                continue
            if target.leaf is None:
                found |= cleartext_forms(cell)
            else:
                for item in json.loads(cell)["items"]:
                    found |= cleartext_forms(item.get(target.leaf))
    return found


def _source_leaves(target: Target, src_cell: Any) -> list[Any]:
    """The source value of each matched leaf of a nested cell, in document order (None stays)."""
    return [item.get(target.leaf) for item in json.loads(src_cell)["items"]]


def _cells(case: Case, target: Target, cell: Any, src_cell: Any) -> Any:
    """The delivered cell of a target, checked against its source cell by row and path.

    A nested cell must keep its untouched sibling, the item count and each item's keys, and a
    leaf is null exactly where the source leaf was null.
    """
    if target.leaf is None:
        return cell
    if cell is None:
        return None
    doc = json.loads(cell)
    if doc.get("keep") != _NESTED_KEEP:
        raise DeliveryError(f"{target.label}: the untouched sibling moved")
    if src_cell is None:
        raise DeliveryError(f"{target.label}: a null source got a document")
    source_items = json.loads(src_cell)["items"]
    if len(doc["items"]) != len(source_items):
        raise DeliveryError(
            f"{target.label}: expected {len(source_items)} items, got {len(doc['items'])}"
        )
    leaves = []
    for src_item, item in zip(source_items, doc["items"], strict=True):
        if set(item) != set(src_item):
            raise DeliveryError(f"{target.label}: an item gained or lost a key")
        if (src_item.get(target.leaf) is None) != (item.get(target.leaf) is None):
            raise DeliveryError(f"{target.label}: a null leaf moved or a populated leaf went null")
        leaves.append(item.get(target.leaf))
    return leaves


_CONTAINERS = (list, tuple, dict, set, frozenset)


def _leaked(value: Any, cleartext: set[Any]) -> bool:
    return value in cleartext or str(value) in cleartext


def _leaves(target: Target, cell: Any) -> list[Any]:
    """The values Rule B judges for one cell. A scalar target delivers a scalar: a container
    holding a legal value, or an empty one, is the wrong shape and never reaches the predicate."""
    if target.leaf is None:
        if isinstance(cell, _CONTAINERS):
            raise DeliveryError(f"{target.label}: a scalar target delivered a container")
        return [cell]
    return list(cell)


def _check(
    case: Case, source: pa.Table, out_rows: list[dict[str, Any]], cleartext: set[Any]
) -> dict[str, dict[str, Any]]:
    expected = source.column("rid").to_pylist()
    got = [r["rid"] for r in out_rows]
    if sorted(got) != sorted(expected):
        raise DeliveryError(f"row ids differ: expected {len(expected)} got {len(got)}")
    by_rid = {r["rid"]: r for r in out_rows}
    delivered: dict[str, dict[str, Any]] = {}
    for i, rid in enumerate(expected):
        row = by_rid[rid]
        delivered[rid] = {}
        for target in case.targets:
            if target.column not in row:
                raise DeliveryError(
                    f"{rid} {target.label}: the target column is missing from the output"
                )
            src = source.column(target.column)[i].as_py()
            cell = _cells(case, target, row[target.column], src)
            delivered[rid][target.label] = cell
            if src is None:
                if cell is not None:
                    raise DeliveryError(f"{rid} {target.label}: a null source got a value")
                continue
            if cell is None:
                raise DeliveryError(f"{rid} {target.label}: a populated source went null")
            src_leaves = [src] if target.leaf is None else _source_leaves(target, src)
            for src_leaf, value in zip(src_leaves, _leaves(target, cell), strict=True):
                if src_leaf is None:
                    continue  # a null leaf stays null, checked by `_cells`
                if value is None:
                    raise DeliveryError(f"{rid} {target.label}: a populated source went null")
                if _leaked(value, cleartext):
                    raise DeliveryError(
                        f"{rid} {target.label}: Rule A, a source value was delivered"
                    )
                if not case.allowed(target, value):
                    raise DeliveryError(f"{rid} {target.label}: Rule B, a value outside the domain")
    return delivered


def _check_companion(
    table_name: str,
    target: Target,
    source: pa.Table,
    out_rows: list[dict[str, Any]],
    cleartext: set[Any],
) -> None:
    """Rule A on a masked column the case does not own (the relationship's two ends): the row
    count holds, nulls stay null, populated cells are delivered and none is a source value."""
    label = f"{table_name}.{target.column}"
    if any(target.column not in r for r in out_rows):
        raise DeliveryError(f"{label}: the target column is missing from the output")
    src = source.column(target.column).to_pylist()
    out = [r[target.column] for r in out_rows]
    if len(out) != len(src):
        raise DeliveryError(f"{label}: expected {len(src)} rows, got {len(out)}")
    if sum(v is None for v in src) != sum(v is None for v in out):
        raise DeliveryError(f"{label}: the null count moved")
    if any(v is not None and _leaked(v, cleartext) for v in out):
        raise DeliveryError(f"{label}: Rule A, a source value was published")


def _read_output(result: Any, tmp: Path, route: str, name: str) -> list[dict[str, Any]]:
    if route == "out_of_core":
        return pq.read_table(tmp / "published" / f"{name}.parquet").to_pylist()
    return result.outputs[name].to_pylist()


def _product_validation(case: Case, result: Any, expected_distinct: int, name: str) -> None:
    metrics = result.quality_metrics
    failed = [c["code"] for c in metrics.get("failed_checks", [])]
    if failed:
        raise DeliveryError(f"product validation failed: {failed}")
    if case.family in {"U", "M"}:
        counts = metrics["quality_summary"]["distinct_counts"]
        record = counts.get(f"{name}.{case.targets[0].column}")
        if record is None:
            raise DeliveryError("no evaluated distinct count for the unique or match column")
        source_distinct = getattr(record, "source_distinct", None)
        if source_distinct is None:
            source_distinct = record["source_distinct"]
        if source_distinct != expected_distinct:
            raise DeliveryError("the distinct count was not taken over the delivered source")


def attempt_case(
    case: Case,
    route: str,
    tmp: Path,
    *,
    keys: Sequence[Any] | None = None,
    key_type: pa.DataType | None = None,
    post_validation: bool = False,
    seed: int | None = None,
    key_provider: Any = THROWAWAY_KEY_PROVIDER,
    ledger: bool = False,
    table: pa.Table | None = None,
    table_name: str = TABLE,
    mutate: Callable[[list[dict[str, Any]]], None] | None = None,
    peer: Peer | None = None,
    extra_config: dict[str, Any] | None = None,
    **run_kwargs: Any,
) -> Delivered | Refused:
    """Run one case on one route: the checked delivery, or the scanned product refusal.

    A `peer` adds a second masked table to the job, and `extra_config` adds top-level config
    (`namespaces`, `relationships`); the peer's rows are checked against the same job-wide canaries.
    """
    tmp.mkdir(parents=True, exist_ok=True)
    key_list = list(keys) if keys is not None else _default_keys(case)
    source = table if table is not None else case.source_table(key_list, key_type)
    with_fk = route in {"sequential", "out_of_core"}
    if with_fk:
        source = source.append_column(
            "fk", pa.array([str(1 + i % 4) for i in range(source.num_rows)])
        )
    raw = _raw_config(
        case,
        tmp,
        source,
        seed=seed,
        name=table_name,
        mutate=mutate,
        with_fk=with_fk,
        peer=peer,
        extra_config=extra_config,
    )
    kwargs: dict[str, Any] = {**ROUTES[route], **run_kwargs}
    sources: dict[str, Any] = {table_name: source}
    if peer is not None:
        assert not with_fk, "a peer table runs on the whole-frame route only"
        sources[peer.name] = peer.table
    if with_fk:
        sources["dim"] = pq.read_table(tmp / "dim.parquet")
    if route == "out_of_core":
        sources = {
            table_name: LazySource(path=tmp / "t.parquet"),
            "dim": LazySource(path=tmp / "dim.parquet"),
        }
        kwargs["sink"] = ParquetTransactionalSink(tmp / "published")
    companions: list[tuple[str, pa.Table, Target]] = []
    if with_fk:
        companions = [
            (table_name, source, Target("fk")),
            ("dim", pq.read_table(tmp / "dim.parquet"), Target("k")),
        ]
    masked = [(source, t) for t in case.targets] + [(tb, t) for _, tb, t in companions]
    if peer is not None:
        masked += [(peer.table, t) for t in peer.targets]
    cleartext = job_cleartext(masked)
    scope = _route_ledger.capture(tmp / "ledger") if ledger else nullcontext([])
    try:
        config = PipelineConfig.model_validate(raw).model_dump()
        with scope as records:
            result = run_pipeline(
                config,
                sources=sources,
                engine_version="mask-value-keyed",
                key_provider=key_provider,
                post_validation=post_validation,
                **kwargs,
            )
    except PRODUCT_REFUSALS as exc:
        return _refused(exc, case, source)
    rows = _check(case, source, _read_output(result, tmp, route, table_name), cleartext)
    peer_rows: dict[str, dict[str, Any]] = {}
    if peer is not None:
        peer_case = replace(case, targets=peer.targets)
        peer_rows = _check(
            peer_case, peer.table, _read_output(result, tmp, route, peer.name), cleartext
        )
    for name, table, target in companions:
        _check_companion(name, target, table, _read_output(result, tmp, route, name), cleartext)
    if post_validation:
        distinct = {k for k in key_list if k is not None}
        _product_validation(case, result, len(distinct), table_name)
    return Delivered(
        case=case,
        keys=key_list,
        rows=rows,
        result=result,
        records=records,
        peer_rows=peer_rows,
    )


def run_case(*args: Any, **kwargs: Any) -> Delivered:
    """`attempt_case` for a run that must deliver: a refusal is re-raised."""
    outcome = attempt_case(*args, **kwargs)
    if isinstance(outcome, Refused):
        raise outcome.exc
    return outcome


def _default_keys(case: Case) -> list[Any]:
    base, _ = case.keys("text", 4)
    return [base[0], base[1], base[0], None, base[2], base[1]]
