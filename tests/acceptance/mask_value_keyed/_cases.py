"""MASK-VALUE-KEYED: the case registry, the typed-source set and the fixture builders.

One `Case` is one masking behavior (plan section 7.1). A case owns its mask config, the source
cells it needs for a list of key values, the targets it writes and an `allowed` predicate that
says which output values are legal for each target (Rule B of the delivery choke point). `allowed`
has no default: a case that cannot say what it may deliver is not a case.

Canaries: every source cell is a distinct, recognisable value that no mask domain can produce
(`Zq0001k`, `7001`, ...), so Rule A (a delivered value is absent from the whole job's cleartext)
can be checked by plain set membership.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

# --- typed sources (AT-3) ---------------------------------------------------------------------

TYPED_SOURCES: tuple[str, ...] = (
    "text",
    "integer",
    "integral_float",
    "fractional_float",
    "naive_timestamp",
    "aware_timestamp",
    "date",
    "decimal",
    "bool",
)
_UTC = dt.timezone.utc


def typed_values(kind: str, n: int) -> tuple[list[Any], pa.DataType]:
    """`n` distinct values of one source type (a bool has two) and the Arrow type to store them."""
    if kind == "text":
        return [f"Zq{i:04d}k" for i in range(n)], pa.string()
    if kind == "integer":
        return [7001 + i for i in range(n)], pa.int64()
    if kind == "integral_float":
        return [8001.0 + i for i in range(n)], pa.float64()
    if kind == "fractional_float":
        return [9001.5 + i for i in range(n)], pa.float64()
    if kind == "naive_timestamp":
        return [dt.datetime(2001, 1, 1 + i, 3, 4, 5) for i in range(n)], pa.timestamp("us")
    if kind == "aware_timestamp":
        return [dt.datetime(2002, 2, 1 + i, 3, 4, 5, tzinfo=_UTC) for i in range(n)], pa.timestamp(
            "us", "UTC"
        )
    if kind == "date":
        return [dt.date(2003, 3, 1 + i) for i in range(n)], pa.date32()
    if kind == "decimal":
        return [Decimal("1234.50") + i for i in range(n)], pa.decimal128(10, 2)
    if kind == "bool":
        return [True, False][:n], pa.bool_()
    raise ValueError(kind)


def cleartext_forms(value: Any) -> set[Any]:
    """Every form a delivered cell could take if it leaked `value`: the typed value and its text."""
    if value is None:
        return set()
    forms: set[Any] = {value, str(value)}
    if isinstance(value, bool):
        forms |= {int(value), str(int(value))}
    elif isinstance(value, (int, float, Decimal)) and float(value) == int(float(value)):
        forms |= {int(float(value)), float(value), str(int(float(value)))}
    elif isinstance(value, (dt.datetime, dt.date)):
        forms.add(value.isoformat())
    if not isinstance(value, str):
        # An error message can show a typed value as its repr, "datetime.datetime(2001, 1, 1, ...)".
        forms.add(repr(value))
    return forms


# --- targets and cases ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    """One masked cell family: a column, or a leaf key inside a `nested` column's `items[*]`."""

    column: str
    leaf: str | None = None

    @property
    def label(self) -> str:
        return self.column if self.leaf is None else f"{self.column}.items[*].{self.leaf}"


Allowed = Callable[[Target, Any], bool]


@dataclass(frozen=True)
class Case:
    """One behavior. `build` returns the mask columns after `rid`; `source` the cells for keys."""

    id: str
    family: str  # R U M S- S+ CAT CP CG FD NC
    build: Callable[[Path], list[dict[str, Any]]]
    source: Callable[[Sequence[Any]], dict[str, pa.Array]]
    targets: tuple[Target, ...]
    allowed: Allowed
    key_column: str  # the column whose cells the AT tests vary
    types: tuple[str, ...] = ("text",)
    # Distinct keys of a typed set. A chapter-preserving code_set case draws corpus codes instead.
    keys: Callable[[str, int], tuple[list[Any], pa.DataType]] = typed_values
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def set_level(self) -> bool:
        return self.family in {"U", "M", "S-", "S+"}

    def source_table(self, keys: Sequence[Any], key_type: pa.DataType | None = None) -> pa.Table:
        cells = self.source(keys)
        if key_type is not None:
            for name, cell in list(cells.items()):
                if cell.to_pylist() == list(keys):
                    cells[name] = pa.array(list(keys), type=key_type)
        return pa.table({"rid": pa.array([f"r{i:03d}" for i in range(len(keys))]), **cells})


_NAME = re.compile(r"[A-Za-z][A-Za-z'.\- ]*")


def _faker_allowed(_target: Target, value: Any) -> bool:
    """A faker first name: letters only, so no digit-bearing canary can pass."""
    return isinstance(value, str) and _NAME.fullmatch(value) is not None


def _faker_case(
    case_id: str, family: str, extra: dict[str, Any] | None = None, **rule: Any
) -> Case:
    def build(_tmp: Path) -> list[dict[str, Any]]:
        return [{"name": "v", "strategy": "faker", "provider": "person_first_name", **rule}]

    return Case(
        id=case_id,
        family=family,
        build=build,
        source=lambda keys: {"v": pa.array(list(keys))},
        targets=(Target("v"),),
        allowed=_faker_allowed,
        key_column="v",
        types=TYPED_SOURCES,
        extra=extra or {},
    )


# --- categorical ----------------------------------------------------------------------------------

CATEGORIES = ["alpha", "beta", "gamma", "delta"]


def _categorical_case(case_id: str, *, weights: bool, flag: bool | None) -> Case:
    def build(_tmp: Path) -> list[dict[str, Any]]:
        cfg: dict[str, Any] = {"categories": list(CATEGORIES)}
        if weights:
            cfg["weights"] = [4, 3, 2, 1]
        rule: dict[str, Any] = {
            "name": "v",
            "strategy": "categorical",
            "namespace": "cat_ns",
            "provider_config": cfg,
        }
        if flag is not None:
            rule["deterministic"] = flag
        return [rule]

    return Case(
        id=case_id,
        family="CAT",
        build=build,
        source=lambda keys: {"v": pa.array(list(keys))},
        targets=(Target("v"),),
        allowed=lambda _t, v: v in CATEGORIES,
        key_column="v",
        types=TYPED_SOURCES,
    )


# --- composite group --------------------------------------------------------------------------------

MEMBERS = ("first_name", "last_name", "email")


def _composite_build(_tmp: Path) -> list[dict[str, Any]]:
    return [
        {
            "name": m,
            "strategy": "faker",
            "provider": "composite_name_email",
            "namespace": "grp",
            "coherent_with": [x for x in MEMBERS if x != m],
        }
        for m in MEMBERS
    ]


def _composite_source(keys: Sequence[Any]) -> dict[str, pa.Array]:
    return {
        "first_name": pa.array([None if k is None else f"{k}" for k in keys]),
        "last_name": pa.array([None if k is None else f"L{k}" for k in keys]),
        "email": pa.array([None if k is None else f"{k}@src.invalid" for k in keys]),
    }


def _composite_allowed(target: Target, value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    if target.column == "email":
        return "@" in value and not value.endswith("src.invalid")
    return _NAME.fullmatch(value) is not None


# CP-person: the group AT-12 needs. `dob` is a delivered output, so it has its own domain.
PERSON_MEMBERS = ("dob", "email", "first_name", "last_name")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _person_build(_tmp: Path) -> list[dict[str, Any]]:
    # No namespace: the group takes the kind scope of its provider.
    return [
        {
            "name": m,
            "strategy": "faker",
            "provider": "composite_person",
            "coherent_with": [x for x in PERSON_MEMBERS if x != m],
        }
        for m in PERSON_MEMBERS
    ]


def _person_source(keys: Sequence[Any]) -> dict[str, pa.Array]:
    base = _composite_source(keys)
    days = [None if k is None else sum(map(ord, str(k))) % 5000 for k in keys]
    dob = [None if d is None else dt.date(1970, 1, 1) + dt.timedelta(days=d) for d in days]
    return {**base, "dob": pa.array(dob, type=pa.date32())}


def _person_allowed(target: Target, value: Any) -> bool:
    if target.column == "dob":
        if isinstance(value, dt.datetime):
            return False
        return isinstance(value, dt.date) or (
            isinstance(value, str) and _ISO_DATE.fullmatch(value) is not None
        )
    return _composite_allowed(target, value)


def _person_case() -> Case:
    return Case(
        id="CP-person",
        family="CP",
        build=_person_build,
        source=_person_source,
        targets=tuple(Target(m) for m in PERSON_MEMBERS),
        allowed=_person_allowed,
        key_column="first_name",
        extra={"own_tests": True},
    )


def _composite_int_source(keys: Sequence[Any]) -> dict[str, pa.Array]:
    """A name-and-email group whose `last_name` member is a real Arrow integer column."""
    return {
        "first_name": pa.array([f"Fn{i}" for i in range(len(keys))]),
        "email": pa.array([f"e{i}@src.invalid" for i in range(len(keys))]),
        "last_name": pa.array(list(keys), type=pa.int64()),
    }


def _composite_int_case() -> Case:
    """The neighbor cell of CP: an integer member beside a null in another row."""
    return Case(
        id="CP-int",
        family="CP",
        build=_composite_build,
        source=_composite_int_source,
        targets=tuple(Target(m) for m in MEMBERS),
        allowed=_composite_allowed,
        key_column="last_name",
        types=("integer",),
        extra={"neighbor": True, "neighbor_only": True},
    )


# --- code_set gen -------------------------------------------------------------------------------------

CORPUS_CODES = [f"{c}{i:02d}" for c in "AB" for i in range(1, 7)]
CORPUS_CHAPTERS = [c for c in "AB" for _ in range(6)]
# The chapter-preserving case sources the first code of each chapter only. Each chapter's output
# alternatives are then disjoint from every source code, so Rule A holds.
PRESERVE_SOURCE_CODES = ["A01", "B01"]


def _write_corpus(
    tmp: Path, codes: Sequence[str] = CORPUS_CODES, chapters: Sequence[str] = CORPUS_CHAPTERS
) -> str:
    path = tmp / f"corpus-{len(codes)}.parquet"
    if not path.exists():
        pq.write_table(
            pa.table(
                {
                    "code": pa.array(list(codes), type=pa.string()),
                    "chapter": pa.array(list(chapters), type=pa.string()),
                },
                metadata={
                    b"decoy_corpus": b"corpus",
                    b"source": b"Test registry",
                    b"source_version": b"1",
                    b"effective_date": b"2026-01-01",
                    b"license": b"Proprietary",
                },
            ),
            str(path),
        )
    return f"customer:{path}"


def _code_set_config(tmp: Path, *, preserve: bool) -> dict[str, Any]:
    return {
        "code_set": "custom",
        "corpus_source": _write_corpus(tmp),
        "mode": "gen",
        "chapter_preserve": preserve,
    }


def _code_set_case(case_id: str, *, preserve: bool) -> Case:
    def keys(kind: str, n: int) -> tuple[list[Any], pa.DataType]:
        if preserve and kind == "text":
            return [PRESERVE_SOURCE_CODES[i % 2] for i in range(n)], pa.string()
        return typed_values(kind, n)

    return Case(
        id=case_id,
        family="CG",
        build=lambda tmp: [
            {
                "name": "v",
                "strategy": "code_set",
                "namespace": "cs_ns",
                "provider_config": _code_set_config(tmp, preserve=preserve),
            }
        ],
        source=lambda keys: {"v": pa.array(list(keys))},
        targets=(Target("v"),),
        allowed=lambda _t, v: v in CORPUS_CODES and not (preserve and v in PRESERVE_SOURCE_CODES),
        key_column="v",
        keys=keys,
        extra={"preserve": preserve},
    )


# --- formula -------------------------------------------------------------------------------------------

FORMULAS = {
    "fa": "randint(5000000, 5999999)",
    "fb": "choice([6000001, 6000002, 6000003, 6000004])",
    "fc": "round(gauss(7500000, 5000))",
    "fd": "8000000 + random()",
}
_FORMULA_RANGE = {
    "fa": (5000000, 5999999),
    "fb": (6000001, 6000004),
    "fc": (7_400_000, 7_600_000),
    "fd": (8000000, 8000001),
}


def _formula_allowed(target: Target, value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    low, high = _FORMULA_RANGE[target.column]
    return low <= value <= high


# --- nested children -----------------------------------------------------------------------------------


def _nested_source(keys: Sequence[Any]) -> dict[str, pa.Array]:
    """Each row holds two distinct leaves under one wildcard and an untouched sibling."""
    docs: list[str | None] = []
    for k in keys:
        if k is None:
            docs.append(None)
            continue
        docs.append(
            json.dumps({"items": [{"n": f"{k}"}, {"n": f"Y{k}"}], "keep": "KEEP"}, sort_keys=True)
        )
    return {"payload": pa.array(docs, type=pa.string())}


def _nested_child_config(strategy: str, tmp: Path) -> dict[str, Any]:
    if strategy == "faker":
        return {"provider": "person_first_name"}
    if strategy == "categorical":
        return {"categories": list(CATEGORIES)}
    if strategy == "code_set":
        return _code_set_config(tmp, preserve=False)
    return {"formula": FORMULAS["fa"]}


def nested_doc(*leaves: Any) -> str:
    """One document of the nested cases: the given leaves under `items[*].n` and a sibling."""
    return json.dumps({"items": [{"n": v} for v in leaves], "keep": "KEEP"}, sort_keys=True)


def _nested_number_source(keys: Sequence[Any]) -> dict[str, pa.Array]:
    """One real JSON number per row (an integer key stays an integer), a null key a null cell."""
    return {"payload": pa.array([None if k is None else nested_doc(k) for k in keys])}


def nested_leaf_keys(key: Any) -> tuple[str, str]:
    """The two leaf values `_nested_source` writes for one key, in document order."""
    return f"{key}", f"Y{key}"


def nested_leaf_map(rows: dict[str, dict[str, Any]], keys: Sequence[Any], target: Target) -> dict:
    """source leaf -> delivered leaf over a nested job. One source leaf delivering two values
    raises, so the map is also the check that a repeated value maps to one output."""
    mapping: dict[str, Any] = {}
    for i, key in enumerate(keys):
        if key is None:
            continue
        delivered = rows[f"r{i:03d}"][target.label]
        for src, out in zip(nested_leaf_keys(key), delivered, strict=True):
            if mapping.setdefault(src, out) != out:
                raise AssertionError(f"leaf {src!r} delivered two values")
    return mapping


BIG_INT = 9007199254740993  # past float64's exact range: 2**53 + 1
BIG_CORPUS = [f"K{i:03d}" for i in range(256)]


def _nested_case(
    strategy: str,
    *,
    case_id: str | None = None,
    namespace: str | None = "payload",
    source: Callable[[Sequence[Any]], dict[str, pa.Array]] = _nested_source,
    corpus: Sequence[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> Case:
    codes = list(corpus) if corpus is not None else CORPUS_CODES

    def child_config(tmp: Path) -> dict[str, Any]:
        if strategy == "code_set" and corpus is not None:
            return {
                **_code_set_config(tmp, preserve=False),
                "corpus_source": _write_corpus(tmp, codes, ["X"] * len(codes)),
            }
        return _nested_child_config(strategy, tmp)

    def build(tmp: Path) -> list[dict[str, Any]]:
        rule = {
            "target": "$.items[*].n",
            "strategy": strategy,
            "strategy_config": child_config(tmp),
        }
        column: dict[str, Any] = {
            "name": "payload",
            "strategy": "nested",
            "provider_config": {"rules": [rule]},
        }
        if namespace is not None:
            column["namespace"] = namespace
        return [column]

    def allowed(_t: Target, value: Any) -> bool:
        if strategy == "categorical":
            return value in CATEGORIES
        if strategy == "code_set":
            return value in codes
        if strategy == "formula":
            return isinstance(value, (int, float)) and 5000000 <= value <= 5999999
        return _faker_allowed(_t, value)

    return Case(
        id=case_id or f"NC-{strategy}",
        family="NC",
        build=build,
        source=source,
        targets=(Target("payload", "n"),),
        allowed=allowed,
        key_column="payload",
        extra={"child": strategy, **(extra or {})},
    )


CASES: dict[str, Case] = {
    c.id: c
    for c in (
        _faker_case("R", "R", extra={"neighbor": True}),
        _faker_case("U", "U", cardinality_mode="unique"),
        _faker_case("M", "M", cardinality_mode="match_source_cardinality"),
        # Two pool slots (a one-value pool has no alternative to a source value and refuses): a
        # scale below 1 refuses unless the fixed draws land on few pool values.
        _faker_case(
            "S-", "S-", cardinality_mode="scale_source_cardinality", scale=0.5, pool_size=2
        ),
        _faker_case("S+", "S+", cardinality_mode="scale_source_cardinality", scale=2),
        _categorical_case("CAT-uniform-omitted", weights=False, flag=None),
        _categorical_case("CAT-weighted-true", weights=True, flag=True),
        _categorical_case("CAT-uniform-false", weights=False, flag=False),
        Case(
            id="CP",
            family="CP",
            build=_composite_build,
            source=_composite_source,
            targets=tuple(Target(m) for m in MEMBERS),
            allowed=_composite_allowed,
            key_column="first_name",
        ),
        _person_case(),
        _composite_int_case(),
        _code_set_case("CG", preserve=False),
        _code_set_case("CG-preserve", preserve=True),
        Case(
            id="FD",
            family="FD",
            build=lambda _tmp: [
                {"name": n, "strategy": "formula", "provider_config": {"formula": f}}
                for n, f in FORMULAS.items()
            ],
            source=lambda keys: {n: pa.array(list(keys)) for n in FORMULAS},
            targets=tuple(Target(n) for n in FORMULAS),
            allowed=_formula_allowed,
            key_column="fa",
            types=("text", "integer"),
            extra={"neighbor": True},
        ),
        Case(
            id="FD-len",
            family="FD",
            build=lambda _tmp: [
                {
                    "name": "fl",
                    "strategy": "formula",
                    "provider_config": {"formula": "9000000 + len(str(value)) + randint(0, 1)"},
                }
            ],
            source=lambda keys: {"fl": pa.array(list(keys))},
            targets=(Target("fl"),),
            allowed=lambda _t, v: isinstance(v, int) and 9000001 <= v <= 9000040,
            key_column="fl",
            types=("integer",),
            extra={"neighbor": True, "neighbor_only": True},
        ),
        Case(
            id="CG-int",
            family="CG",
            build=lambda tmp: [
                {
                    "name": "v",
                    "strategy": "code_set",
                    "namespace": "cs_ns",
                    "provider_config": {
                        "code_set": "custom",
                        "corpus_source": _write_corpus(tmp, ["7", "8", "9", "10"], ["X"] * 4),
                        "mode": "gen",
                        "chapter_preserve": True,
                    },
                }
            ],
            source=lambda keys: {"v": pa.array(list(keys))},
            targets=(Target("v"),),
            allowed=lambda _t, v: v in {"8", "9", "10"},
            key_column="v",
            types=("integer",),
            keys=lambda kind, n: ([7] * n, pa.int64()),
            extra={"neighbor": True, "neighbor_only": True},
        ),
        *(_nested_case(s) for s in ("faker", "categorical", "code_set", "formula")),
        # No namespace on the column or the child: both take the strategy default scope.
        _nested_case("faker", case_id="NC-faker-default", namespace=None),
        _nested_case("formula", case_id="NC-formula-default", namespace=None),
        # A real JSON integer leaf: only the neighbor tests use these (a null or float next door).
        _nested_case(
            "code_set",
            case_id="NC-code_set-int",
            source=_nested_number_source,
            corpus=BIG_CORPUS,
            extra={"neighbor_only": True, "numeric": True},
        ),
        _nested_case(
            "formula",
            case_id="NC-formula-int",
            source=_nested_number_source,
            extra={"neighbor_only": True, "numeric": True},
        ),
    )
}


def families(*names: str) -> list[Case]:
    return [c for c in CASES.values() if c.family in names]


def case_params(*families: str, only: tuple[str, ...] = ()) -> list[Any]:
    """pytest params for the cases of some families (all when none), or exactly the ids in `only`.

    A neighbor-only case (a fixture that is only meaningful beside a null) and a case with its
    own tests (`own_tests`, a specialized fixture) are left out of the generic tests.
    """
    import pytest

    return [
        pytest.param(c, id=c.id)
        for c in CASES.values()
        if (not families or c.family in families)
        and (
            c.id in only if only else not (c.extra.get("neighbor_only") or c.extra.get("own_tests"))
        )
    ]
