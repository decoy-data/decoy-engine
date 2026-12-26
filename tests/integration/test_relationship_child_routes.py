"""What a run publishes in a relationship child key column that declares a mask, on every route.

For a refused shape the assertion is on the output first: a build without the rule fails here
because a source key is in the published child column.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import PipelineConfig
from decoy_engine.errors import ConfigError
from decoy_engine.execution import ParquetTransactionalSink, _pipeline_routing
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.plan import PlanCompileError
from tests._routing_overrides import override_routing

KEYS = ["alice1", "bobby2", "carol3", "davey4"]
ORPHAN = "orpha9"
WIDE = ("full_frame", "sequential", "auto")
ALL = (*WIDE, "out_of_core")
RULE = "relationship_child_rule_mismatch"
POLICY = "relationship_orphan_policy_unmasked"
ORDER = "relationship_key_order_unsupported"

PASS = {"strategy": "passthrough"}
FOLLOW = {"strategy": "from_parent"}
HASH = {"strategy": "hash", "namespace": "n"}
FAKER = {"strategy": "faker", "provider": "person_email", "namespace": "n"}
SHUFFLE = {"strategy": "shuffle", "namespace": "n", "deterministic": True}
LONG = {"strategy": "truncate", "provider_config": {"length": 9}}
SHORT = {"strategy": "truncate", "provider_config": {"length": 4}}
GATED = {**HASH, "when": "g == 'x'"}

Table = tuple[list[str], dict[str, Any]]


def _run(
    tmp_path: Path, mode: str, tables: dict[str, Table], *links: tuple[str, str, str], **extra: Any
) -> dict[str, list[Any]]:
    sources: dict[str, pa.Table] = {}
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {},
        "targets": {},
        "tables": [],
        "relationships": [
            {
                "parent": {"table": parent, "columns": ["k"]},
                "children": [{"table": child, "columns": ["k"]}],
                "orphan_policy": policy,
                "namespace": "n",
            }
            for parent, child, policy in links
        ],
        **extra,
    }
    for name, (keys, rule) in tables.items():
        gate = ["x" if i % 2 == 0 else "y" for i in range(len(keys))]
        sources[name] = pa.table({"k": keys, "g": gate})
        path = tmp_path / f"{name}.parquet"
        pq.write_table(sources[name], path)
        raw["sources"][name] = {"type": "file", "path": str(path), "format": "parquet"}
        out = str(tmp_path / f"{name}.out.parquet")
        raw["targets"][name] = {"type": "file", "path": out, "format": "parquet"}
        columns = [{"name": "k", **rule}, {"name": "g", **PASS}]
        raw["tables"].append({"name": name, "columns": columns})
    config = PipelineConfig.model_validate(raw).model_dump()
    result = run_pipeline(config, sources, engine_version="0.1.0", execution_mode=mode)
    return {name: result.outputs[name].column("k").to_pylist() for name in tables}


REFUSED: dict[str, tuple[str, tuple[str, ...], dict[str, Table], tuple[tuple[str, str, str], ...]]]
REFUSED = {
    "unmasked parent": (RULE, ALL, {"a": (KEYS, PASS), "b": (KEYS, HASH)}, (("a", "b", "fail"),)),
    "gated parent": (RULE, WIDE, {"a": (KEYS, GATED), "b": (KEYS, HASH)}, (("a", "b", "fail"),)),
    "short key": (RULE, ALL, {"a": (KEYS, LONG), "b": (KEYS, HASH)}, (("a", "b", "fail"),)),
    "orphan under an unmasked middle": (
        RULE,
        ALL,
        {"a": (KEYS, HASH), "b": (KEYS, PASS), "c": ([*KEYS, ORPHAN], HASH)},
        (("a", "b", "fail"), ("b", "c", "remap")),
    ),
    "orphan kept above remap": (
        POLICY,
        ALL,
        {"a": (KEYS, HASH), "b": ([*KEYS, ORPHAN], HASH), "c": ([ORPHAN], HASH)},
        (("a", "b", "preserve"), ("b", "c", "remap")),
    ),
    "orphan kept above fail": (
        POLICY,
        ALL,
        {"a": (KEYS, HASH), "b": ([*KEYS, ORPHAN], HASH), "c": ([ORPHAN], HASH)},
        (("a", "b", "warn"), ("b", "c", "fail")),
    ),
    "lone orphan under shuffle": (
        POLICY,
        WIDE,
        {"a": (KEYS, SHUFFLE), "b": ([*KEYS, ORPHAN], FOLLOW)},
        (("a", "b", "remap"),),
    ),
}
REFUSED_RUNS = [
    pytest.param(name, mode, id=f"{name}-{mode}")
    for name, row in REFUSED.items()
    for mode in row[1]
]


@pytest.mark.parametrize(("name", "mode"), REFUSED_RUNS)
def test_no_source_key_is_published_under_a_declared_mask(
    tmp_path: Path, name: str, mode: str
) -> None:
    code, _, tables, links = REFUSED[name]
    child = list(tables)[-1]
    source = tables[child][0]
    published: list[Any] = []
    refusal = None
    try:
        published = _run(tmp_path, mode, tables, *links)[child]
    except PlanCompileError as exc:
        refusal = exc.code
    kept = [i for i, (out, src) in enumerate(zip(published, source, strict=False)) if out == src]
    assert not kept, f"source keys published in the masked child, rows {kept}"
    assert refusal == code


class _ForeignSink(ParquetTransactionalSink):
    """A sink the engine cannot read back, so the key check does not run before the commit."""


Keyed = dict[str, dict[str, tuple[list[str], dict[str, Any] | None]]]
Link = tuple[str, str, str, str]


def _run_keyed(
    tmp_path: Path,
    mode: str,
    tables: Keyed,
    *links: Link,
    policy: str | tuple[str, ...] = "fail",
    loader: bool = False,
    **options: Any,
) -> dict[str, pa.Table]:
    """Tables given as `{table: {column: (values, rule)}}`; links as `("a", "k,j", "m", "k,j")`."""
    policies = (policy,) * len(links) if isinstance(policy, str) else policy
    end = {"type": "file", "format": "parquet"}
    data = {n: pa.table({c: v for c, (v, _) in cols.items()}) for n, cols in tables.items()}
    for name, source in data.items():
        pq.write_table(source, tmp_path / f"{name}.parquet")
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, "unconfigured_column_policy": "warn"},
        "sources": {n: {**end, "path": str(tmp_path / f"{n}.parquet")} for n in tables},
        "targets": {n: {**end, "path": str(tmp_path / f"{n}.out.parquet")} for n in tables},
        "tables": [
            {"name": n, "columns": [{"name": c, **r} for c, (_, r) in cols.items() if r]}
            for n, cols in tables.items()
        ],
        "relationships": [
            {
                "parent": {"table": parent, "columns": pcols.split(",")},
                "children": [{"table": child, "columns": ccols.split(",")}],
                "orphan_policy": each,
                "namespace": "n",
            }
            for (parent, pcols, child, ccols), each in zip(links, policies, strict=True)
        ],
    }
    config = PipelineConfig.model_validate(raw).model_dump()
    out = tmp_path / "published"
    sink = _ForeignSink(out)
    sources: dict[str, pa.Table] = data
    if loader:
        sources = {}
        options["source_loader"] = data.__getitem__
        options["source_loader_schemas"] = {n: table.schema for n, table in data.items()}
    result = run_pipeline(
        config, sources, engine_version="0.1.0", execution_mode=mode, sink=sink, **options
    )
    # The full-frame route returns its tables; the others write them to the sink.
    returned = result.outputs
    return {
        n: returned[n] if n in returned else pq.read_table(out / f"{n}.parquet") for n in tables
    }


ONE, TWO, ORG = ["1", "2"], ["2", "1"], ["A", "A"]
KS, JS = ["k1", "k2"], ["j1", "j2"]


def _tenants(rule: dict[str, Any]) -> dict[str, tuple[Keyed, tuple[Link, ...], str]]:
    """Shapes that read a member of a composite child key in a ring: tables, links, the member."""
    ids = {"id": (ONE, HASH), "ref": (["3", "4"], HASH)}
    others = {"id": (["3", "4"], HASH), "ref": (ONE, HASH)}
    pair = {"id": (ONE, HASH), "boss": (TWO, HASH)}
    return {
        "self": (
            {"e": {"org": (ORG, rule), **pair}},
            (("e", "org,id", "e", "org,boss"),),
            "org",
        ),
        "swapped": (
            {"e": {"org": (["X", "Y"], rule), "alt": (["Y", "X"], rule), **pair}},
            (("e", "org,alt,id", "e", "alt,org,boss"),),
            "org",
        ),
        "mutual": (
            {"a": {"org": (ORG, rule), **ids}, "b": {"org": (ORG, rule), **others}},
            (("a", "org,id", "b", "org,ref"), ("b", "org,id", "a", "org,ref")),
            "org",
        ),
        "own table": (
            {
                "a": {"k": (KS, rule), "j": (JS, HASH)},
                "m": {"k": (KS, FOLLOW), "j": (JS, FOLLOW), "b0": (KS, FOLLOW)},
            },
            (("a", "k,j", "m", "k,j"), ("m", "k", "m", "b0")),
            "b0",
        ),
    }


@pytest.mark.parametrize(
    ("shape", "mode"),
    [
        *((s, m) for s in ("self", "swapped") for m in WIDE),
        *(("mutual", m) for m in ("full_frame", "auto")),
        *(("own table", m) for m in ("sequential", "auto")),
    ],
)
def test_a_masked_member_read_in_a_ring_is_not_published(
    tmp_path: Path, shape: str, mode: str
) -> None:
    tables, links, column = _tenants(HASH)[shape]
    published: set[str] = set()
    refusal = None
    try:
        for name, out in _run_keyed(tmp_path, mode, tables, *links).items():
            if column in tables[name]:
                published |= set(out.column(column).to_pylist()) & set(tables[name][column][0])
    except PlanCompileError as exc:
        refusal = exc.code
    assert not published, "source values published"
    assert refusal == ORDER


@pytest.mark.parametrize("shape", ["self", "swapped", "mutual", "own table"])
def test_an_unmasked_member_read_in_a_ring_still_runs(tmp_path: Path, shape: str) -> None:
    tables, links, _ = _tenants(PASS)[shape]
    out = _run_keyed(tmp_path, "auto", tables, *links)
    for parent, pcols, child, ccols in links:
        above = {tuple(r.values()) for r in out[parent].select(pcols.split(",")).to_pylist()}
        below = {tuple(r.values()) for r in out[child].select(ccols.split(",")).to_pylist()}
        assert below <= above
    masked = "boss" if "e" in tables else "ref" if "b" in tables else "j"
    for name, cols in tables.items():
        if masked in cols:
            assert not set(out[name].column(masked).to_pylist()) & set(cols[masked][0])


@pytest.mark.parametrize("mode", WIDE)
@pytest.mark.parametrize("last", ["b0", "z9"])
@pytest.mark.parametrize("member", ["listed", "from_parent", "unlisted"])
@pytest.mark.parametrize("read", ["k", "j,k"])
def test_a_later_table_never_gets_a_source_key(
    tmp_path: Path, mode: str, last: str, member: str, read: str
) -> None:
    """`a.(k,j)` to `m.(k,j)`, then `m.k` or `m.(j,k)` to a last table. The full-frame order reads
    `m` too early when the last table sorts first, and refuses the job."""
    rule = {"listed": HASH, "from_parent": FOLLOW, "unlisted": None}[member]
    values = {"k": KS, "j": JS}
    names = {c: f"last_{c}" for c in read.split(",")}
    tables: Keyed = {
        "a": {"k": (KS, HASH), "j": (JS, HASH)},
        "m": {"k": (KS, rule), "j": (JS, FOLLOW)},
        last: {names[c]: (values[c], HASH) for c in names},
    }
    links = (("a", "k,j", "m", "k,j"), ("m", read, last, ",".join(names.values())))
    if mode == "full_frame" and last == "b0":
        with pytest.raises(PlanCompileError) as err:
            _run_keyed(tmp_path, mode, tables, *links)
        assert (err.value.code, err.value.path) == (ORDER, f"tables.m.columns.{min(names)}")
        return
    out = _run_keyed(tmp_path, mode, tables, *links)
    for column, name in names.items():
        assert not set(out[last].column(name).to_pylist()) & set(values[column])
        assert out[last].column(name).to_pylist() == out["a"].column(column).to_pylist()


def _items(last: str, tenant: dict[str, Any] = HASH) -> tuple[Keyed, tuple[Link, ...]]:
    """Users, orders and items that carry one tenant id; `last` names the items table."""
    org = (["t1", "t2"], tenant)
    tables: Keyed = {
        "users": {"org": org, "id": (["u1", "u2"], HASH)},
        "orders": {"org": org, "id": (["o1", "o2"], HASH), "user": (["u1", "u2"], HASH)},
        last: {"org": org, "order": (["o1", "o2"], HASH)},
    }
    links = (("users", "org,id", "orders", "org,user"), ("orders", "org,id", last, "org,order"))
    return tables, links


@pytest.mark.parametrize("policy", ["fail", "preserve"])
@pytest.mark.parametrize("last", ["items", "zitems"])
@pytest.mark.parametrize("mode", ["sequential", "auto"])
def test_a_masked_tenant_id_reaches_a_later_table_masked(
    tmp_path: Path, mode: str, last: str, policy: str
) -> None:
    tables, links = _items(last)
    out = _run_keyed(tmp_path, mode, tables, *links, policy=policy)
    assert not _source_cells(tables, out)
    assert out[last].column("org").to_pylist() == out["users"].column("org").to_pylist()
    assert out[last].column("order").to_pylist() == out["orders"].column("id").to_pylist()


@pytest.mark.parametrize("loader", [False, True], ids=["resident", "loader"])
@pytest.mark.parametrize("policy", ["fail", "preserve"])
def test_full_frame_refuses_a_later_table_it_would_run_too_early(
    tmp_path: Path, policy: str, loader: bool
) -> None:
    tables, links = _items("items")
    with pytest.raises(PlanCompileError) as err:
        _run_keyed(tmp_path, "full_frame", tables, *links, policy=policy, loader=loader)
    assert (err.value.code, err.value.path) == (ORDER, "tables.orders.columns.org")
    assert not (tmp_path / "published").exists()


@pytest.mark.parametrize(("last", "tenant"), [("zitems", HASH), ("items", PASS)])
def test_full_frame_runs_a_later_table_in_a_safe_order(
    tmp_path: Path, last: str, tenant: dict[str, Any]
) -> None:
    tables, links = _items(last, tenant)
    out = _run_keyed(tmp_path, "full_frame", tables, *links)
    assert out[last].column("order").to_pylist() == out["orders"].column("id").to_pylist()
    assert _source_cells(tables, out) == (set() if tenant is HASH else {"t1", "t2"})


def _star(
    tenant: dict[str, Any], keys: int, *, swap: bool = False
) -> tuple[Keyed, tuple[Link, ...]]:
    """`orders` with `keys` composite foreign keys that share the tenant id."""
    org = (["t1", "t2"], tenant)
    tables: Keyed = {"orders": {"org": org}}
    links: list[Link] = []
    for i in range(keys):
        values = ([f"u{i}1", f"u{i}2"], HASH)
        tables[f"p{i}"] = {"org": org, "id": values}
        tables["orders"][f"r{i}"] = values
        odd = swap and i % 2 == 1
        parent, child = ("id,org", f"r{i},org") if odd else ("org,id", f"org,r{i}")
        links.append((f"p{i}", parent, "orders", child))
    return tables, tuple(links)


def _source_cells(tables: Keyed, out: dict[str, pa.Table]) -> set[str]:
    return {
        cell
        for name, cols in tables.items()
        for column, (values, _) in cols.items()
        for cell in set(out[name].column(column).to_pylist()) & set(values)
    }


@pytest.mark.parametrize("policy", ["fail", "preserve", "warn", "remap"])
@pytest.mark.parametrize(("keys", "swap"), [(2, False), (2, True), (3, False), (3, True)])
@pytest.mark.parametrize("mode", ALL)
def test_a_masked_member_of_several_composite_keys_is_masked_or_refused(
    tmp_path: Path, mode: str, keys: int, swap: bool, policy: str
) -> None:
    tables, links = _star(HASH, keys, swap=swap)
    if mode in ("full_frame", "sequential"):
        with pytest.raises(PlanCompileError) as err:
            _run_keyed(tmp_path, mode, tables, *links, policy=policy)
        assert err.value.code == ORDER
        assert err.value.path == "tables.orders.columns.org"
        assert not (tmp_path / "published").exists()
        return
    out = _run_keyed(tmp_path, mode, tables, *links, policy=policy)
    assert not _source_cells(tables, out)
    for parent, pcols, child, ccols in links:
        above, below = out[parent].select(pcols.split(",")), out[child].select(ccols.split(","))
        assert [c.to_pylist() for c in below.columns] == [c.to_pylist() for c in above.columns]


@pytest.mark.parametrize("policy", ["fail", "preserve"])
@pytest.mark.parametrize("why", ["small input", "strategy", "full frame"])
def test_auto_refuses_a_shared_masked_member_when_it_picks_a_pandas_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str, policy: str
) -> None:
    tables, links = _star(HASH, 2)
    options: dict[str, Any] = {}
    if why == "strategy":  # the out-of-core route declines a `faker` parent key
        for i in range(2):
            tables[f"p{i}"]["id"] = (tables[f"p{i}"]["id"][0], FAKER)
    elif why == "full frame":  # only the full-frame route computes the report
        options["fidelity_report"] = True
    routes: list[str] = []
    real = _pipeline_routing.decide_execution_route

    def record(*args: Any, **kwargs: Any) -> tuple[str, str]:
        chosen = real(*args, **kwargs)
        routes.append(chosen[0])
        return chosen

    monkeypatch.setattr(_pipeline_routing, "decide_execution_route", record)
    with (
        override_routing(byte_estimate=why != "small input"),
        pytest.raises(PlanCompileError) as err,
    ):
        _run_keyed(tmp_path, "auto", tables, *links, policy=policy, **options)
    assert err.value.code == ORDER
    assert set(routes) == {"full_frame" if why == "full frame" else "sequential"}
    assert not (tmp_path / "published").exists()


@pytest.mark.parametrize("mode", ALL)
def test_an_unmasked_member_of_several_composite_keys_runs_on_every_route(
    tmp_path: Path, mode: str
) -> None:
    tables, links = _star(PASS, 3, swap=True)
    out = _run_keyed(tmp_path, mode, tables, *links)
    for i in range(3):
        assert out["orders"].column(f"r{i}").to_pylist() == out[f"p{i}"].column("id").to_pylist()
    assert _source_cells(tables, out) == {"t1", "t2"}


@pytest.mark.parametrize("mode", ["full_frame", "auto"])
@pytest.mark.parametrize("name", ["a_city", "z_city"])
def test_a_key_member_that_a_joint_mask_also_writes_is_refused(
    tmp_path: Path, name: str, mode: str
) -> None:
    """The joint mask runs before the key `(org, r0)` under one name and after it under the other."""
    pool = tmp_path / "pool.parquet"
    pq.write_table(pa.table({"id": [0, 1], name: ["c1", "c2"], "org": ["o1", "o2"]}), pool)
    tables, links = _star(PASS, 1)
    tables["orders"]["org"] = (tables["orders"]["org"][0], FOLLOW)
    options = {"columns": [name, "org"], "reference": f"customer:{pool}", "key_by": "seq"}
    joint = {"strategy": "joint_mask", "provider_config": options}
    tables["orders"] |= {name: (["x", "y"], joint), "seq": (["7", "8"], PASS)}
    with pytest.raises(PlanCompileError) as err:
        _run_keyed(tmp_path, mode, tables, *links, policy="preserve")
    assert (err.value.code, err.value.path) == (ORDER, "tables.orders.columns.org")
    assert not (tmp_path / "published").exists()


# The published cells of the two-key job on the out-of-core route, recorded before the refusal
# above was added.
STAR_DIGEST = "fc9078fdc57e0ffea86ae8b4ae72d7eb1fd6dad07a04c1ecd524f8a7c235f2ea"


@pytest.mark.parametrize("mode", ["auto", "out_of_core"])
@pytest.mark.parametrize(
    "policies",
    [
        ("preserve", "preserve"),
        ("preserve", "warn"),
        ("warn", "warn"),
        ("fail", "fail"),
        ("fail", "remap"),
        ("remap", "remap"),
    ],
)
def test_the_out_of_core_output_of_a_shared_masked_member_does_not_move(
    tmp_path: Path, mode: str, policies: tuple[str, ...]
) -> None:
    tables, links = _star(HASH, 2)
    out = _run_keyed(tmp_path, mode, tables, *links, policy=policies)
    cells = {n: [out[n].schema.to_string(), out[n].to_pydict()] for n in sorted(out)}
    digest = hashlib.sha256(json.dumps(cells, sort_keys=True).encode()).hexdigest()
    assert digest == STAR_DIGEST


@pytest.mark.parametrize("policies", [("fail", "preserve"), ("preserve", "fail")])
@pytest.mark.parametrize("mode", ALL)
def test_a_shared_masked_member_under_policies_that_disagree_is_refused(
    tmp_path: Path, mode: str, policies: tuple[str, ...]
) -> None:
    tables, links = _star(HASH, 2)
    orphan = policies.index("preserve")
    values, rule = tables["orders"][f"r{orphan}"]
    tables["orders"][f"r{orphan}"] = ([ORPHAN, *values[1:]], rule)
    tenants: list[Any] = []
    refusal = None
    try:
        out = _run_keyed(tmp_path, mode, tables, *links, policy=policies)
        tenants = out["orders"].column("org").to_pylist()
    except PlanCompileError as exc:
        refusal = (exc.code, exc.path)
    assert not {"t1", "t2"} & set(tenants)
    assert refusal == (POLICY, "relationships[1].orphan_policy")


def _own_key(composite_first: bool) -> tuple[Keyed, tuple[Link, ...]]:
    """`orders.org` is a key of its own to `tenants` and a member of the key to `users`."""
    org, user = (["t1", "t2"], HASH), (["u1", "u2"], HASH)
    tables: Keyed = {
        "tenants": {"id": org},
        "users": {"org": org, "id": user},
        "orders": {"org": org, "user": user},
    }
    links = (("tenants", "id", "orders", "org"), ("users", "org,id", "orders", "org,user"))
    return tables, links[::-1] if composite_first else links


# The published cells of that job, recorded before the rules above were added.
OWN_KEY_DIGEST = "a54e2ef77543ac1e7c122f707cac69fd7a57b3bb773e7a5b90e0349fab010f33"


@pytest.mark.parametrize("composite_first", [False, True])
@pytest.mark.parametrize(
    "policies",
    [("fail", "fail"), ("preserve", "preserve"), ("preserve", "warn"), ("remap", "remap")],
)
@pytest.mark.parametrize("mode", ALL)
def test_a_key_of_its_own_beside_a_composite_key_keeps_its_output(
    tmp_path: Path, mode: str, policies: tuple[str, ...], composite_first: bool
) -> None:
    tables, links = _own_key(composite_first)
    out = _run_keyed(tmp_path, mode, tables, *links, policy=policies)
    assert not _source_cells(tables, out)
    cells = json.dumps({n: out[n].to_pydict() for n in sorted(out)}, sort_keys=True)
    assert hashlib.sha256(cells.encode()).hexdigest() == OWN_KEY_DIGEST


@pytest.mark.parametrize("composite_first", [False, True])
@pytest.mark.parametrize("policies", [("fail", "preserve"), ("preserve", "fail")])
@pytest.mark.parametrize("mode", ALL)
def test_a_key_of_its_own_under_a_policy_that_disagrees_is_refused(
    tmp_path: Path, mode: str, policies: tuple[str, ...], composite_first: bool
) -> None:
    tables, links = _own_key(composite_first)
    with pytest.raises(PlanCompileError) as err:
        _run_keyed(tmp_path, mode, tables, *links, policy=policies)
    assert (err.value.code, err.value.path) == (POLICY, "relationships[1].orphan_policy")
    assert not (tmp_path / "published").exists()


def _name_bundle() -> Keyed:
    """A parent key of two columns, and a child table where a lone `first_name` names a bundle."""
    names, ids = ["Smith", "Jones"], ["id1", "id2"]
    bundle = {"strategy": "faker", "provider": "composite_name_email"}
    return {
        "p": {"surname": (names, HASH), "id": (ids, HASH)},
        "child": {
            "last_name": (names, FOLLOW),
            "ref": (ids, FOLLOW),
            "first_name": (["Al", "Bo"], bundle),
            "email": (["al@x.test", "bo@x.test"], PASS),
        },
    }


@pytest.mark.parametrize("mode", WIDE)
def test_a_key_member_that_a_bundle_writes_outside_its_group_is_refused(
    tmp_path: Path, mode: str
) -> None:
    tables = _name_bundle()
    link = ("p", "surname,id", "child", "last_name,ref")
    refs: list[Any] = []
    refusal = None
    try:
        out = _run_keyed(tmp_path, mode, tables, link, policy="preserve")
        refs = out["child"].column("ref").to_pylist()
    except PlanCompileError as exc:
        refusal = (exc.code, exc.path)
    assert not {"id1", "id2"} & set(refs)
    assert refusal == (ORDER, "tables.child.columns.last_name")
    assert not (tmp_path / "published").exists()


@pytest.mark.parametrize("mode", ALL)
def test_a_bundle_that_writes_no_key_member_leaves_a_chain_alone(tmp_path: Path, mode: str) -> None:
    keys = ["k1", "k2"]
    bundle = {"strategy": "faker", "provider": "composite_name_email"}
    tables: Keyed = {
        "a": {"k": (keys, HASH)},
        "b": {
            "k": (keys, HASH),
            "first_name": (["Al", "Bo"], bundle),
            "last_name": (["Smith", "Jones"], PASS),
            "email": (["al@x.test", "bo@x.test"], PASS),
        },
        "c": {"k": (keys, HASH)},
    }
    links = (("a", "k", "b", "k"), ("b", "k", "c", "k"))
    if mode == "out_of_core":
        with pytest.raises(ConfigError):  # the route takes no bundle, as before
            _run_keyed(tmp_path, mode, tables, *links)
        return
    out = _run_keyed(tmp_path, mode, tables, *links)
    masked = out["a"].column("k").to_pylist()
    assert not set(masked) & set(keys)
    assert out["b"].column("k").to_pylist() == out["c"].column("k").to_pylist() == masked


ACCEPTED = [
    pytest.param(parent, child, mode, id=f"{label}-{mode}")
    for label, parent, child, modes in (
        ("hash-hash", HASH, HASH, ALL),
        ("hash-from_parent", HASH, FOLLOW, WIDE),
        ("hash-passthrough", HASH, PASS, ALL),
        ("hash-faker", HASH, FAKER, ALL),
        ("faker-from_parent", FAKER, FOLLOW, WIDE),
        ("truncate-truncate", SHORT, SHORT, ALL),
    )
    for mode in modes
]


@pytest.mark.parametrize(("parent", "child", "mode"), ACCEPTED)
def test_an_accepted_child_takes_the_masked_parent_key(
    tmp_path: Path, parent: dict[str, Any], child: dict[str, Any], mode: str
) -> None:
    out = _run(tmp_path, mode, {"a": (KEYS, parent), "b": (KEYS[::-1], child)}, ("a", "b", "fail"))
    assert out["b"] == out["a"][::-1]
    assert not set(out["b"]) & set(KEYS)


@pytest.mark.parametrize("mode", ALL)
def test_remap_masks_an_orphan_down_a_chain(tmp_path: Path, mode: str) -> None:
    tables = {"a": (KEYS, HASH), "b": ([*KEYS, ORPHAN], HASH), "c": ([ORPHAN, KEYS[0]], HASH)}
    out = _run(tmp_path, mode, tables, ("a", "b", "remap"), ("b", "c", "remap"))
    assert out["c"] == [out["b"][-1], out["a"][0]]
    assert ORPHAN not in out["b"] and not set(out["c"]) & {ORPHAN, *KEYS}


@pytest.mark.parametrize("mode", ALL)
def test_an_unmasked_key_declared_on_both_ends_still_runs(tmp_path: Path, mode: str) -> None:
    out = _run(tmp_path, mode, {"a": (KEYS, PASS), "b": (KEYS, PASS)}, ("a", "b", "fail"))
    assert out["b"] == KEYS
