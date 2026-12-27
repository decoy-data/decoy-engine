"""Cases shared by the `email_mask` tests."""

from __future__ import annotations

from typing import Any


class _Str(str):
    pass


GOOD_OPTIONS = [{"keep": "domain"}, {"keep": "domain_class"}]

# (provider_config, the fault `keep_problem` names)
BAD_OPTIONS: list[tuple[Any, str]] = [
    ({"keep": True}, "keep_invalid"),
    ({"keep": 1}, "keep_invalid"),
    ({"keep": "Domain"}, "keep_invalid"),
    ({"keep": "DOMAIN_CLASS"}, "keep_invalid"),
    ({"keep": "domain "}, "keep_invalid"),
    ({"keep": ""}, "keep_invalid"),
    ({"keep": None}, "keep_invalid"),
    ({}, "keep_invalid"),
    ({"keep": ["domain"]}, "keep_invalid"),
    ({"keep": {"domain": 1}}, "keep_invalid"),
    ({"keep": _Str("domain")}, "keep_invalid"),
    ({"keep": "domain", "extra": 1}, "option_unknown"),
    ({"other": "domain"}, "option_unknown"),
    (None, "keep_invalid"),
    ("domain", "keep_invalid"),
    (["keep"], "keep_invalid"),
]


def column(name: str = "email", strategy: str = "email_mask", **extra: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {"name": name, "strategy": strategy, "namespace": "ns"}
    if strategy == "email_mask":
        entry["provider_config"] = {"keep": "domain"}
    entry.update(extra)
    return entry


def job(*columns: dict[str, Any], **extra: Any) -> dict[str, Any]:
    """A config of one masked table `users`."""
    sources = {"users": {"type": "file", "format": "csv", "path": "/dev/null"}}
    return {
        "sources": sources,
        "tables": [{"name": "users", "columns": list(columns)}],
        **extra,
    }


def tables(relationships: list[tuple], **by_table: list[dict[str, Any]]) -> dict[str, Any]:
    """A config of several tables joined by `(parent, parent_cols, child, child_cols, policy)`."""
    return {
        "sources": {
            name: {"type": "file", "format": "csv", "path": "/dev/null"} for name in by_table
        },
        "tables": [{"name": name, "columns": cols} for name, cols in by_table.items()],
        "relationships": [
            {
                "parent": {"table": p, "columns": list(pc)},
                "children": [{"table": c, "columns": list(cc)}],
                "orphan_policy": policy,
            }
            for p, pc, c, cc, policy in relationships
        ],
    }


KEEP = "plan.email_mask_keep_invalid"
OPTION = "plan.email_mask_option_unknown"
SETTING = "plan.email_mask_setting_unsupported"
NESTED = "plan.email_mask_unsupported_in_nested"
ENDS = "plan.email_mask_relationship_ends_differ"
NAMESPACE_REQUIRED = "plan.email_mask_requires_namespace"
CONTAINER = "plan.config_container_invalid"
CONTAINER_AT = "tables[0].columns[0].provider_config"
AT = "tables.users.columns.email"


def _keep_cases() -> list[tuple[str, dict[str, Any], str, str]]:
    cases = []
    for config, fault in BAD_OPTIONS:
        code = KEEP if fault == "keep_invalid" else OPTION
        whole = fault == "option_unknown" or type(config) is not dict
        path = f"{AT}.provider_config" if whole else f"{AT}.provider_config.keep"
        if config is not None and type(config) is not dict:
            code, path = CONTAINER, CONTAINER_AT  # the container rule reads the config first
        cases.append((f"option {config!r}", job(column(provider_config=config)), code, path))
    no_key = column()
    del no_key["provider_config"]
    cases.append(("no provider_config", job(no_key), KEEP, f"{AT}.provider_config"))
    return cases


def _namespace_cases() -> list[tuple[str, dict[str, Any], str, str]]:
    bare = column()
    del bare["namespace"]
    return [("no namespace", job(bare), NAMESPACE_REQUIRED, f"{AT}.namespace")]


def _setting_cases() -> list[tuple[str, dict[str, Any], str, str]]:
    values: dict[str, Any] = {
        "vault": True,
        "allow_collisions": True,
        "scale": 2.0,
        "pool_size": 10,
        "backend_type": "faker",
        "error_policy": "quarantine",
        "output_format": "%Y",
        "sentinel_to_null": ["x"],
        "when": "email == 'x'",
    }
    cases = [
        (f"column {key}", job(column(**{key: value})), SETTING, f"{AT}.{key}")
        for key, value in values.items()
    ]
    cases.append(
        (
            "cardinality unique",
            job(column(cardinality_mode="unique")),
            SETTING,
            f"{AT}.cardinality_mode",
        )
    )
    cases.append(("unknown column key", job(column(later=1)), SETTING, f"{AT}.later"))
    return cases


def _nested_cases() -> list[tuple[str, dict[str, Any], str, str]]:
    child = {"keep": "domain"}
    single = column(
        strategy="nested",
        provider_config={"target": "$.a", "strategy": "email_mask", "strategy_config": child},
    )
    rules = column(
        strategy="nested",
        provider_config={
            "rules": [
                {"target": "$.a", "strategy": "redact"},
                {"target": "$.b", "strategy": "email_mask", "strategy_config": child},
            ]
        },
    )
    return [
        ("nested single", job(single), NESTED, f"{AT}.provider_config.strategy"),
        ("nested rules", job(rules), NESTED, f"{AT}.provider_config.rules[1].strategy"),
    ]


def _pair(
    parent: dict[str, Any], child: dict[str, Any], policy: str = "preserve"
) -> dict[str, Any]:
    return tables([("p", ["email"], "c", ["email"], policy)], p=[parent], c=[child])


def chain(first: str, second: str) -> dict[str, Any]:
    """`a.email` -> `b.email` -> `c.email`, with the two orphan policies."""
    return tables(
        [("a", ["email"], "b", ["email"], first), ("b", ["email"], "c", ["email"], second)],
        a=[column()],
        b=[column()],
        c=[column()],
    )


def _relationship_cases() -> list[tuple[str, dict[str, Any], str, str]]:
    end = "tables.c.columns.email.strategy"
    other_keep = column(provider_config={"keep": "domain_class"})
    from_parent = {"name": "email", "strategy": "from_parent"}
    cases = [
        ("other keep", _pair(column(), other_keep), ENDS, end),
        ("other namespace", _pair(column(), column(namespace="other")), ENDS, end),
        ("child hash", _pair(column(), column(strategy="hash")), ENDS, end),
        ("child passthrough", _pair(column(), column(strategy="passthrough")), ENDS, end),
        ("child from_parent", _pair(column(), from_parent), ENDS, end),
        ("parent hash", _pair(column(strategy="hash"), column()), ENDS, end),
    ]
    composite = tables(
        [("p", ["id", "email"], "c", ["id", "email"], "preserve")],
        p=[column("id", "hash"), column()],
        c=[column("id", "hash"), other_keep],
    )
    cases.append(("composite second position", composite, ENDS, end))
    third = tables(
        [("a", ["email"], "b", ["email"], "fail"), ("b", ["email"], "c", ["email"], "fail")],
        a=[column()],
        b=[column()],
        c=[other_keep],
    )
    cases.append(("chain with one differing column", third, ENDS, end))
    self_ref = tables(
        [("t", ["email"], "t", ["manager"], "preserve")],
        t=[column(), column("manager", namespace="other")],
    )
    cases.append(("self reference", self_ref, ENDS, "tables.t.columns.manager.strategy"))
    for first in ("preserve", "warn"):
        for second in ("remap", "fail"):
            cases.append((f"{first} then {second}", chain(first, second), ENDS, end))
    return cases


ACCEPTED_JOBS: list[tuple[str, dict[str, Any]]] = [
    ("domain", job(column())),
    ("domain_class", job(column(provider_config={"keep": "domain_class"}))),
    ("reuse and deterministic", job(column(cardinality_mode="reuse", deterministic=True))),
    (
        "defaults spelled out",
        job(
            column(
                cardinality_mode=None,
                deterministic=False,
                provider=None,
                scale=None,
                coherent_with=[],
                vault=False,
                allow_collisions=False,
                when=None,
            )
        ),
    ),
    ("equal ends", _pair(column(), column())),
    (
        "composite, equal email ends",
        tables(
            [("p", ["id", "email"], "c", ["id", "email"], "preserve")],
            p=[column("id", "hash"), column()],
            c=[column("id", "passthrough"), column()],
        ),
    ),
    ("preserve then preserve", chain("preserve", "preserve")),
    ("preserve then warn", chain("preserve", "warn")),
    ("remap then fail", chain("remap", "fail")),
    ("fail then remap", chain("fail", "remap")),
    (
        "self reference, equal ends",
        tables([("t", ["email"], "t", ["manager"], "fail")], t=[column(), column("manager")]),
    ),
    (
        "no email_mask",
        _pair(column(strategy="hash"), column(strategy="passthrough"), "remap"),
    ),
]

REFUSED_JOBS: list[tuple[str, dict[str, Any], str, str]] = [
    *_keep_cases(),
    *_setting_cases(),
    *_namespace_cases(),
    *_nested_cases(),
    *_relationship_cases(),
]
