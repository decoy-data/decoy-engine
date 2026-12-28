"""A foreign key child whose rule differs from its parent key's rule stops before the run.

Every job is written as YAML and goes through the public entries: `PipelineConfig`,
`run_config_only_checks` and `run_pipeline` on each route. A refused job publishes nothing. An
accepted one gives the child the masked values of its parent key.
"""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from decoy_engine import PipelineConfig, run_config_only_checks
from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.plan import PlanCompileError

DIFFERS = "relationship_child_rule_differs"
PANDAS = ("full_frame", "sequential")
ALL = (*PANDAS, "out_of_core")
KEYS = ["alice1", "bobby2", "carol3"]
CHILD_KEYS = ["carol3", "alice1", "alice1"]
MARKER = "marker7731"

JOB = """
version: 2
global_settings: {{seed: 7, unconfigured_column_policy: {policy}}}
sources:
  customers: {{type: file, format: parquet, path: customers.parquet}}
  orders: {{type: file, format: parquet, path: orders.parquet}}
targets:
  customers: {{type: file, format: parquet, path: customers.out.parquet}}
  orders: {{type: file, format: parquet, path: orders.out.parquet}}
tables:
  - name: customers
    columns:
      - {{name: id, {parent}}}
      - {{name: note, strategy: passthrough}}
  - name: orders
    columns:
{child}
      - {{name: note, strategy: passthrough}}
relationships:
  - parent: {{table: customers, columns: [id]}}
    children: [{{table: orders, columns: [customer]}}]
    orphan_policy: {orphans}
    namespace: people
"""

HASH = "strategy: hash, namespace: people"
FPE = "strategy: fpe, namespace: people, provider_config: {charset: 'abcdefghijklmnopqrstuvwxyz'}"
FAKER = "strategy: faker, provider: person_email, namespace: people"
CUT = "strategy: truncate, provider_config: {length: 3}"


def job(parent: str, child: str | None, orphans: str = "fail", policy: str = "error") -> str:
    line = "" if child is None else f"      - {{name: customer, {child}}}"
    return JOB.format(parent=parent, child=line, orphans=orphans, policy=policy)


def run_tables(
    root: Path, text: str, mode: str, tables: dict[str, dict[str, list[str]]]
) -> dict[str, pa.Table]:
    """Every table a run of the YAML `text` published."""
    raw = yaml.safe_load(text)
    sources = {name: pa.table(columns) for name, columns in tables.items()}
    for name, table in sources.items():
        pq.write_table(table, root / f"{name}.parquet")
        raw["sources"][name]["path"] = str(root / f"{name}.parquet")
        raw["targets"][name]["path"] = str(root / f"{name}.out.parquet")
    config = PipelineConfig.model_validate(raw).model_dump()
    sink = ParquetTransactionalSink(root / "published")
    done = run_pipeline(config, sources, engine_version="0.1.0", execution_mode=mode, sink=sink)
    return {
        n: done.outputs[n]
        if n in done.outputs
        else pq.read_table(root / "published" / f"{n}.parquet")
        for n in sources
    }


def run(root: Path, text: str, mode: str) -> tuple[dict[str, str], list[str]]:
    """The masked value of each customer id, and the child column the run published."""
    notes = ["n"] * 3
    tables = {
        "customers": {"id": KEYS, "note": notes},
        "orders": {"customer": CHILD_KEYS, "note": notes},
    }
    out = run_tables(root, text, mode, tables)
    masked = dict(zip(KEYS, out["customers"].column("id").to_pylist(), strict=True))
    return masked, out["orders"].column("customer").to_pylist()


def validate(text: str) -> None:
    run_config_only_checks(PipelineConfig.model_validate(yaml.safe_load(text)).model_dump())


REFUSED = {
    "another strategy": (HASH, "strategy: redact"),
    "the job of the report": (FPE, "strategy: redact"),
    "another provider": (FAKER, "strategy: faker, provider: person_full_name"),
    "another option": (HASH, f"{HASH}, provider_config: {{truncate: 8}}"),
    "another namespace": (HASH, "strategy: hash, namespace: others"),
    "a flag on one side": (HASH, f"{HASH}, deterministic: true"),
    "a default on one side": (FPE, f"{FPE[:-1]}, preserve_separators: true}}"),
    "a replacement of another type": (
        "strategy: redact, provider_config: {redact_with: true}",
        "strategy: redact, provider_config: {redact_with: 1}",
    ),
    "passthrough": (HASH, "strategy: passthrough"),
    "a when on the child": (HASH, f"{HASH}, when: \"note == 'n'\""),
    "from_parent with a when": (HASH, "strategy: from_parent, when: \"note == 'n'\""),
}


@pytest.mark.parametrize("orphans", ["fail", "preserve", "warn", "remap"])
@pytest.mark.parametrize("mode", ALL)
@pytest.mark.parametrize("name", REFUSED)
def test_a_child_rule_that_differs_stops_the_run(
    tmp_path: Path, name: str, mode: str, orphans: str
) -> None:
    published: list[str] = []
    refusal = None
    try:
        published = run(tmp_path, job(*REFUSED[name], orphans), mode)[1]
    except PlanCompileError as exc:
        refusal = (exc.code, exc.path)
    assert not published, "the run ignored the rule of the child and published its parent's values"
    assert refusal == (DIFFERS, "tables.orders.columns.customer.strategy")
    assert not (tmp_path / "published").exists()


@pytest.mark.parametrize("name", REFUSED)
def test_validate_refuses_the_same_job(name: str) -> None:
    with pytest.raises(PlanCompileError) as err:
        validate(job(*REFUSED[name]))
    assert (err.value.code, err.value.path) == (DIFFERS, "tables.orders.columns.customer.strategy")


def test_a_namespace_other_than_the_relationships_is_refused(tmp_path: Path) -> None:
    """The parent key writes none, so it masks under the one of the relationship. A run compares
    the two in its namespace registry first."""
    text = job(
        "strategy: faker, provider: person_email",
        "strategy: faker, provider: person_email, namespace: others",
    )
    with pytest.raises(PlanCompileError) as err:
        validate(text)
    assert (err.value.code, err.value.path) == (DIFFERS, "tables.orders.columns.customer.strategy")
    with pytest.raises(PlanCompileError) as err:
        run(tmp_path, text, "auto")
    assert err.value.code == "namespace_ambiguity"


def test_the_message_says_why_and_how_to_fix_it() -> None:
    with pytest.raises(PlanCompileError) as err:
        validate(job(HASH, f"strategy: redact, provider_config: {{redact_with: {MARKER}}}"))
    text = str(err.value)
    assert "must hold the same masked values" in text
    assert "Write from_parent on the child, or give it the rule of the parent key" in text
    assert "takes no when" in text
    assert MARKER not in text


def _chain(first: str, middle: str, last: str, *, below: str = "fail") -> str:
    """customers.id to orders.customer to notes.customer."""
    raw = yaml.safe_load(job(first, middle))
    end = {"type": "file", "format": "parquet", "path": "notes.parquet"}
    raw["sources"]["notes"], raw["targets"]["notes"] = end, {**end, "path": "notes.out.parquet"}
    column = {"name": "customer", **yaml.safe_load("{" + last + "}")}
    raw["tables"].append({"name": "notes", "columns": [column]})
    raw["relationships"].append(
        {
            "parent": {"table": "orders", "columns": ["customer"]},
            "children": [{"table": "notes", "columns": ["customer"]}],
            "orphan_policy": below,
            "namespace": "people",
        }
    )
    return yaml.safe_dump(raw)


FOLLOW = "strategy: from_parent"
REDACT = "strategy: redact"


@pytest.mark.parametrize("middle", [HASH, FOLLOW])
def test_a_grandchild_is_compared_with_the_rule_at_the_top(middle: str) -> None:
    validate(_chain(HASH, middle, HASH))
    with pytest.raises(PlanCompileError) as err:
        validate(_chain(HASH, middle, REDACT))
    assert (err.value.code, err.value.path) == (DIFFERS, "tables.notes.columns.customer.strategy")


def test_a_middle_rule_with_no_effect_is_refused() -> None:
    with pytest.raises(PlanCompileError) as err:
        validate(_chain(HASH, REDACT, FOLLOW))
    assert (err.value.code, err.value.path) == (DIFFERS, "tables.orders.columns.customer.strategy")


@pytest.mark.parametrize("mode", PANDAS)
def test_a_middle_rule_that_masks_the_orphans_below_keeps_working(
    tmp_path: Path, mode: str
) -> None:
    out = run_tables(
        tmp_path,
        _chain(HASH, REDACT, FOLLOW, below="remap"),
        mode,
        {
            "customers": {"id": KEYS, "note": ["n"] * 3},
            "orders": {"customer": CHILD_KEYS, "note": ["n"] * 3},
            "notes": {"customer": ["alice1", "orpha9"]},
        },
    )
    masked = out["customers"].column("id").to_pylist()
    assert out["notes"].column("customer").to_pylist() == [masked[0], "REDACTED"]


@pytest.mark.parametrize("last", [HASH, REDACT])
def test_a_rule_must_match_the_rule_of_the_orphans_too(last: str) -> None:
    """A key of `notes` is hashed when `orders` holds it and redacted when it does not."""
    with pytest.raises(PlanCompileError) as err:
        validate(_chain(HASH, REDACT, last, below="remap"))
    assert (err.value.code, err.value.path) == (DIFFERS, "tables.notes.columns.customer.strategy")
    validate(_chain(HASH, HASH, HASH, below="remap"))


def test_a_when_on_a_middle_key_is_refused_whatever_its_rule_does() -> None:
    with pytest.raises(PlanCompileError) as err:
        validate(_chain(HASH, f"{REDACT}, when: \"note == 'n'\"", FOLLOW, below="remap"))
    assert (err.value.code, err.value.path) == (DIFFERS, "tables.orders.columns.customer.strategy")


def test_the_message_for_a_middle_key_keeps_its_rule() -> None:
    """`from_parent` there leaves the orphans of the table below with no rule."""
    middle = f"{REDACT}, when: \"note == 'n'\""
    with pytest.raises(PlanCompileError) as err:
        validate(_chain(HASH, middle, FOLLOW, below="remap"))
    assert "Keep the rule and remove the when" in str(err.value)
    assert "from_parent" not in str(err.value)
    with pytest.raises(PlanCompileError) as err:
        validate(_chain(HASH, middle, FOLLOW))
    assert "Write from_parent" in str(err.value)


def test_two_bindings_of_the_namespaces_block_are_a_difference() -> None:
    raw = yaml.safe_load(job(*["strategy: faker, provider: person_email"] * 2))
    del raw["relationships"][0]["namespace"]
    raw["namespaces"] = {"one": {"declared_by": ["customers.id"]}}
    validate(yaml.safe_dump(raw))
    raw["namespaces"]["two"] = {"declared_by": ["orders.customer"]}
    with pytest.raises(PlanCompileError) as err:
        validate(yaml.safe_dump(raw))
    assert (err.value.code, err.value.path) == (DIFFERS, "tables.orders.columns.customer.strategy")


ACCEPTED = {
    "from_parent": (HASH, "strategy: from_parent", PANDAS),
    "the same rule": (HASH, HASH, ALL),
    "the same options": (CUT, CUT, ALL),
    "a faker rule with no namespace": (FAKER, "strategy: faker, provider: person_email", PANDAS),
    "from_parent under a when": (f"{HASH}, when: \"note == 'n'\"", "strategy: from_parent", PANDAS),
    "an unmasked key": ("strategy: passthrough", "strategy: passthrough", ALL),
}


@pytest.mark.parametrize(
    ("name", "mode"), [(name, mode) for name, row in ACCEPTED.items() for mode in row[2]]
)
def test_a_child_rule_that_agrees_runs(tmp_path: Path, name: str, mode: str) -> None:
    parent, child, _ = ACCEPTED[name]
    validate(job(parent, child))
    masked, published = run(tmp_path, job(parent, child), mode)
    assert published == [masked[key] for key in CHILD_KEYS]
