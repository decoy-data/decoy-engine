"""What the mask root keys, and what every fixed source looks like."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.determinism import PURPOSE_LEAD, strategy_label
from decoy_engine.generation.composite import frame_members
from decoy_engine.generation.pool import faker_key_bytes
from decoy_engine.kernel import canonicalize_derive_source
from tests.acceptance.key_purposes._cases import CASES, EXTRA_CASES, NAMES, Case
from tests.acceptance.key_purposes._run import (
    MASK_ROOT,
    ROUTE_KWARGS,
    end_state,
    recording,
    run,
)

JOBS = {**CASES, **EXTRA_CASES}
# Names still on the mask root: a job that uses one cannot yet meet the promise.
PENDING = frozenset(
    {
        "bucket_perturb", "categorical", "code_set", "<composite>", "date_shift", "faker",
        "formula", "fpe", "group_key", "grouped_series", "joint_mask", "shuffle",
        "text_mask", "tokenize", "windowed_date",
    }
)  # fmt: skip


def _route_cases() -> Iterator[Any]:
    for name, case in JOBS.items():
        marks = (
            [pytest.mark.xfail(strict=True, reason="its root is the mask root")]
            if PENDING & set(case.labels)
            else []
        )
        for route in case.routes:
            yield pytest.param(route, name, marks=marks, id=f"{route}-{name}")


def _strategies(case: Case) -> set[str]:
    """Every strategy name the job's columns and nested leaves select, plus the edge passthrough."""
    names = {"passthrough", *case.labels}
    for _table, columns in case.tables.values():
        names |= {column["strategy"] for column in columns}
    return names


@pytest.mark.parametrize(("route", "name"), _route_cases())
def test_the_mask_root_keys_only_tokens_and_strategy_roots(
    route: str, name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    case = JOBS[name]
    with recording(monkeypatch) as calls:
        result = run(tmp_path, case.tables, **ROUTE_KWARGS[route], **case.kwargs())
    assert result.outputs
    tokens = {canonicalize_derive_source(value) for value in NAMES} if name == "hash" else set()
    assert {source for _, source in calls.root_frames} == tokens
    drawing = {strategy_label(label) for label in case.labels}
    allowed = {strategy_label(n) for n in _strategies(case) - {"hash"}}
    assert drawing <= set(calls.root_labels) <= allowed
    assert calls.root_direct == []
    # A positional draw is keyed on the job seed: neither the mask root nor a strategy root.
    assert calls.root_positional == []
    assert MASK_ROOT not in calls.positional_keys


# --- rule 3: a fixed source is a purpose source or a frozen tag --------------------------------

# Exact sources a strategy derives beside no value-keyed source of the same frame shape.
FROZEN_EXACT = {
    b"ff1-key/v1": "frozen derivation tag (compatibility contract 3.1); 9 bytes of ASCII",
    b"joint_mask/keyed_row/v1": "the joint_mask root derives no value-keyed source",
    b"decoy.code_set.keyed_access.v1": "becomes a purpose source",
}
FROZEN_PREFIXES = {
    b"tokenize-key/v1": "the label of the tokenize subkey, followed by the vault scope",
    b"joint_mask/null_fallback/v1": "the joint_mask root derives no value-keyed source",
    b"joint_mask/gen_row/v1": "the joint_mask root derives no value-keyed source",
}
FROZEN_IN_NAMESPACE = {
    "faker/pool-build": (re.compile(rb""), "becomes a purpose source"),
    "faker/one-to-one-order": (re.compile(rb"(?s).+"), "becomes a purpose source"),
    "decoy.shuffle.unkeyed/v1": (
        re.compile(rb"\d{16}/\d+:.+/\d+:.+"),
        "the shuffle column identity; the shuffle root derives no value-keyed source",
    ),
}


def _leaves(cells: list[Any]) -> list[Any]:
    """The values inside JSON document cells: what a `nested` rule reads."""
    docs = [c for c in cells if isinstance(c, str) and c.startswith("{")]
    return [value for doc in docs for value in json.loads(doc).values()]


def _canonical_values(case: Case) -> set[bytes]:
    """Every value-keyed source the job's cells can give."""
    found: set[bytes] = set()
    for table, columns in case.tables.values():
        for name in table.column_names:
            for cell in [*table.column(name).to_pylist(), *_leaves(table.column(name).to_pylist())]:
                found |= {
                    canonicalize_derive_source(cell),
                    faker_key_bytes(cell),
                    str(cell).encode("utf-8"),
                }
        # A grouped draw keys on the row position (windowed_date on twice it), a composite on the frame of its members.
        found |= {canonicalize_derive_source(row) for row in range(2 * table.num_rows)}
        if any("coherent_with" in column for column in columns):
            frame = table.to_pandas()
            found |= set(frame_members([frame[column["name"]] for column in columns]))
    return found


def _is_frozen(namespace: str, source: bytes) -> bool:
    if source in FROZEN_EXACT or source.startswith(tuple(FROZEN_PREFIXES)):
        return True
    rule = FROZEN_IN_NAMESPACE.get(namespace)
    return rule is not None and rule[0].fullmatch(source) is not None


@pytest.mark.parametrize("name", list(JOBS))
def test_a_fixed_source_is_a_purpose_source_or_a_frozen_tag(
    name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    case = JOBS[name]
    end_state(monkeypatch)
    with recording(monkeypatch) as calls:
        run(tmp_path, case.tables, **ROUTE_KWARGS["full_frame"], **case.kwargs())
    canonical = _canonical_values(case)
    unknown = [
        (namespace, source)
        for namespace, source in calls.frames
        if source not in canonical
        and not source.startswith(PURPOSE_LEAD)
        and not _is_frozen(namespace, source)
    ]
    assert unknown == []
    # A raw HMAC under a strategy root (text_mask) reads a span of a cell.
    text = [
        str(cell).encode("utf-8")
        for table, _ in case.tables.values()
        for column in table.column_names
        for cell in table.column(column).to_pylist()
    ]
    assert [m for m in calls.direct if not any(m in cell for cell in text)] == []
