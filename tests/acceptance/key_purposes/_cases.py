"""One job per name that draws. `labels` are the strategy roots the job must make."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

NAMES = ["alice", "bob", "carol", "alice"]
CARDS = ["4111111111", "5500005555", "3400000000", "6011000990"]
DATES = ["2020-01-10", "2021-03-04", "1999-12-31", "2020-02-01"]
ENDS = ["2020-01-20", "2021-03-09", "2000-01-09", "2020-02-11"]
ICD = ["A000", "E119", "I10", "A000"]
NOTES = ["call 555-0101", "mail a@example.com", "plain", "call 555-0101"]
EMAILS = ["a@acme.com", "b@gmail.com", "no-at-sign", "a@acme.com"]
# One address in a prefix of 20 or more host bits and one in a shorter one: both host orders.
IPS = ["198.51.100.23", "10.1.2.3", "2001:db8::1", "198.51.100.23"]
JSON_DOCS = ['{"a":"alice"}', '{"a":"bob"}', '{"a":"alice"}', '{"a":"carol"}']


class Vault:
    """The smallest token vault a `tokenize` column accepts."""

    derivation_scope = b"\x11" * 32

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], str] = {}

    def lookup_existing(self, namespace: str, plaintext: str) -> str | None:
        return self.rows.get((namespace, plaintext))

    def put(self, namespace: str, plaintext: str, token: str) -> str:
        return self.rows.setdefault((namespace, plaintext), token)


@dataclass(frozen=True)
class Case:
    tables: dict[str, tuple[pa.Table, list[dict[str, Any]]]]
    labels: tuple[str, ...]
    routes: tuple[str, ...] = ("full_frame",)
    extra: dict[str, Any] = field(default_factory=dict)
    vault: bool = False

    def kwargs(self) -> dict[str, Any]:
        return {**self.extra, **({"token_vault_writer": Vault()} if self.vault else {})}


ALL = ("full_frame", "sequential", "chunked", "out_of_core")
NOT_OUT_OF_CORE = ("full_frame", "sequential", "chunked")
IN_MEMORY = ("full_frame", "chunked")


def _column(name: str, strategy: str, **more: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **more}


def _one(values: list[Any], column: dict[str, Any], *others: Any) -> dict[str, Any]:
    data = {column["name"]: values}
    columns = [column]
    for name, cells, strategy in others:
        data[name] = cells
        columns.append(_column(name, strategy))
    return {"t": (pa.table(data), columns)}


def _single(
    name: str, values: list[Any], strategy: str, routes: tuple[str, ...], **more: Any
) -> Case:
    return Case(
        _one(values, _column(name, strategy, **more)),
        (strategy,),
        routes=routes,
        vault=strategy == "tokenize",
    )


def _group(policy: str = "remap") -> Case:
    parent = pa.table({"a": CARDS[:3], "b": ["x", "y", "z"]})
    child = pa.table({"a": [CARDS[0], "9999999999"], "b": ["x", "q"]})
    columns = [
        _column("a", "fpe", namespace="na", provider_config={"charset": "digits"}),
        _column("b", "shuffle", namespace="nb"),
    ]
    plain = [_column("a", "passthrough"), _column("b", "passthrough")]
    return Case(
        {"p": (parent, columns), "c": (child, plain)},
        ("fpe", "shuffle"),
        routes=("full_frame", "sequential"),
        extra={
            "relationships": [
                {
                    "parent": {"table": "p", "columns": ["a", "b"]},
                    "children": [{"table": "c", "columns": ["a", "b"]}],
                    "orphan_policy": policy,
                    "namespace": "grp",
                }
            ]
        },
    )


def _address() -> Case:
    member = {
        "strategy": "faker",
        "provider": "composite_city_state_zip",
        "dtype": "string",
    }
    table = pa.table(
        {
            "city": ["Austin", "Boston", "Austin"],
            "state": ["TX", "MA", "TX"],
            "zip": ["1", "2", "1"],
        }
    )
    columns = [
        {"name": "city", "coherent_with": ["state", "zip"], **member},
        {"name": "state", "coherent_with": ["city", "zip"], **member},
        {"name": "zip", "coherent_with": ["city", "state"], **member},
    ]
    return Case(
        {"t": (table, columns)}, ("<composite>",), routes=("full_frame", "sequential", "chunked")
    )


FPE = {"charset": "digits"}
SHIFT = {"min_days": -300, "max_days": 300, "date_format": "%Y-%m-%d"}
CASES: dict[str, Case] = {
    "hash": Case(_one(NAMES, _column("v", "hash", namespace="ns")), ()),
    "fpe": _single("v", CARDS, "fpe", ALL, namespace="ns", provider_config=FPE),
    "tokenize": _single("v", NAMES, "tokenize", IN_MEMORY, namespace="ns"),
    "email_mask": _single(
        "v",
        EMAILS,
        "email_mask",
        NOT_OUT_OF_CORE,
        namespace="ns",
        provider_config={"keep": "domain"},
    ),
    "ip_prefix": _single(
        "v",
        IPS,
        "ip_prefix",
        NOT_OUT_OF_CORE,
        namespace="ns",
        provider_config={"keep_bits_v4": 24, "keep_bits_v6": 48},
    ),
    "shuffle": _single("v", NAMES, "shuffle", NOT_OUT_OF_CORE, namespace="ns"),
    "categorical": _single(
        "v", NAMES, "categorical", ALL, namespace="ns", provider_config={"categories": ["x", "y"]}
    ),
    "date_shift": _single(
        "v", DATES, "date_shift", NOT_OUT_OF_CORE, namespace="ns", provider_config=SHIFT
    ),
    "bucket_perturb": _single(
        "v",
        DATES,
        "bucket_perturb",
        ALL,
        namespace="ns",
        provider_config={"bucket": "month", "date_format": "%Y-%m-%d"},
    ),
    "group_key": Case(
        {
            "t": (
                pa.table({"g": NAMES, "p": CARDS}),
                [
                    _column("g", "passthrough"),
                    _column("k", "group_key", provider_config={"group_by": "g"}),
                    _column("p", "passthrough"),
                ],
            )
        },
        ("group_key",),
        routes=("full_frame", "sequential", "chunked"),
    ),
    "code_set": _single(
        "v", ICD, "code_set", ALL, namespace="ns", provider_config={"code_set": "icd10"}
    ),
    "joint_mask": Case(
        {
            "t": (
                pa.table(
                    {
                        "zip": ["78701", "02108", "78701"],
                        "city": ["a", "b", "c"],
                        "state": ["TX", "MA", "TX"],
                        "id": ["p1", "p2", "p1"],
                    }
                ),
                [
                    _column(
                        "zip",
                        "joint_mask",
                        provider_config={
                            "columns": ["zip", "city", "state"],
                            "reference": "us_zip5_city_state",
                            "key_by": "id",
                        },
                    ),
                    _column("city", "passthrough"),
                    _column("state", "passthrough"),
                    _column("id", "passthrough"),
                ],
            )
        },
        ("joint_mask",),
        routes=("full_frame", "sequential", "chunked"),
    ),
    "faker": _single(
        "v", NAMES, "faker", ALL, namespace="ns", provider="person_first_name", deterministic=True
    ),
    "formula": _single(
        "v",
        NAMES,
        "formula",
        NOT_OUT_OF_CORE,
        namespace="ns",
        provider_config={"formula": "randint(1, 1000)"},
    ),
    "text_mask": _single("v", NOTES, "text_mask", ALL, namespace="ns"),
    "grouped_series": Case(
        {
            "t": (
                pa.table({"g": ["a", "a", "b", "b"], "o": [1, 2, 1, 2], "v": [1, 2, 3, 4]}),
                [
                    _column("g", "passthrough"),
                    _column("o", "passthrough"),
                    _column(
                        "v",
                        "grouped_series",
                        provider_config={"group_by": "g", "order_by": "o"},
                    ),
                ],
            )
        },
        ("grouped_series",),
        routes=("full_frame", "sequential", "chunked"),
    ),
    "windowed_date": Case(
        {
            "t": (
                pa.table({"start": DATES, "end": ENDS}),
                [
                    _column("start", "passthrough"),
                    _column(
                        "end",
                        "windowed_date",
                        provider_config={"anchor": "start", "min_days": 1, "max_days": 30},
                    ),
                ],
            )
        },
        ("windowed_date",),
        routes=("full_frame", "sequential", "chunked"),
    ),
    "<composite>": _address(),
    "<group>": _group(),
}

# Cases that are not names of their own: a leaf rule inside `nested` runs under the leaf's root,
# and a positional column reads the job seed.
EXTRA_CASES: dict[str, Case] = {
    "nested_fpe_leaf": Case(
        _one(
            ['{"a":"4111111111"}', '{"a":"5500005555"}'],
            _column(
                "v",
                "nested",
                namespace="ns",
                provider_config={"target": "$.a", "strategy": "fpe", "strategy_config": FPE},
            ),
        ),
        ("fpe",),
        routes=("full_frame", "sequential", "chunked"),
    ),
    "nested_faker_leaf": Case(
        _one(
            JSON_DOCS,
            _column(
                "v",
                "nested",
                namespace="ns",
                provider="person_first_name",
                provider_config={"target": "$.a", "strategy": "faker"},
            ),
        ),
        ("faker",),
        routes=("full_frame", "sequential", "chunked"),
    ),
    "faker_unique": _single(
        "v",
        NAMES,
        "faker",
        IN_MEMORY,
        namespace="ns",
        provider="person_first_name",
        deterministic=True,
        cardinality_mode="unique",
    ),
    "categorical_positional": _single(
        "v",
        NAMES,
        "categorical",
        ALL,
        deterministic=False,
        provider_config={"categories": ["x", "y"]},
    ),
}
